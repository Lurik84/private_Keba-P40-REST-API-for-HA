"""Record session measurements from the existing wallbox status updates."""

import time
from datetime import datetime
from math import isfinite

from homeassistant.helpers.storage import Store

from .const import DEFAULT_ACTIVE_INTERVAL, DOMAIN, NOMINAL_VOLTAGE, PHASE_COUNTS
from .energy import account, periods, read_sample, reconcile, summarize

MAX_CURVES = 10
MAX_POINTS = 240
MAX_SAMPLE_GAP_SECONDS = 90
SAVE_INTERVAL_SECONDS = 120
CHARGING_THRESHOLD_KW = 0.1


def measurement(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value):
        return value
    return None


def current_from_configs(configs):
    """Read the milliamp limit consistently in controls and stored curves."""
    for config in configs:
        if not isinstance(config, dict) or config.get("key") != "max_available_current":
            continue
        value = config.get("value")
        if isinstance(value, bool):
            return None
        try:
            current = int(value)
        except (TypeError, ValueError, OverflowError):
            return None
        return current if current >= 0 else None
    return None


def power_kw(wallbox):
    """Only a confirmed pause can stand in for a missing power reading."""
    meter = wallbox.get("meter")
    value = measurement(meter.get("totalActivePower")) if isinstance(meter, dict) else None
    if value is not None:
        return value / 1_000_000
    return 0 if wallbox.get("state") == "SUSPENDED" else None


def meter_lines(wallbox):
    meter = wallbox.get("meter")
    lines = meter.get("lines") if isinstance(meter, dict) else None
    return lines if isinstance(lines, list) else []


def phase_currents(wallbox):
    return {
        line["socketPhase"]: current
        for line in meter_lines(wallbox)
        if isinstance(line, dict) and line.get("socketPhase") in ("L1", "L2", "L3")
        and (current := measurement(line.get("current"))) is not None
    }


def _timestamp(value):
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError, OverflowError):
        return None


def _accumulate(curve, sample, max_gap):
    points = curve["points"]
    segment = 0
    if points:
        previous = points[-1]
        seconds = sample[0] - previous[0]
        segment = previous[4] + (seconds > max_gap)
        if 0 < seconds <= max_gap and previous[1] is not None:
            if previous[1] >= CHARGING_THRESHOLD_KW:
                curve["charging_s"] += seconds
                curve["kw_seconds"] += previous[1] * seconds
            else:
                curve["paused_s"] += seconds
        if seconds == 0:
            points.pop()

    if sample[1] is not None:
        curve["peak_kw"] = max(curve["peak_kw"] or 0, sample[1])
    points.append([*sample, segment])
    if len(points) > MAX_POINTS:
        curve["points"] = [*points[:-1:2], points[-1]]


def _public_curve(curve):
    return {
        "energy": summarize(curve["energy"]) if "energy" in curve else None,
        "meter_warning": bool(curve.get("meter_mismatch") or curve.get("meter_reset")),
        "start": curve["start"],
        "end": curve["end"],
        "charging_s": curve["charging_s"],
        "paused_s": curve["paused_s"],
        "peak_kw": curve["peak_kw"],
        "observed_energy_kwh": curve["observed_energy_kwh"],
        "charging_average_kw": (
            round(curve["kw_seconds"] / curve["charging_s"], 2)
            if curve["charging_s"] else None
        ),
        "points": curve["points"].copy(),
    }


class KebaSessionMetrics:
    def __init__(self, hass, entry_id):
        self._hass = hass
        self.sample = None
        self.balance = {}
        self.session = None
        self._previous = None
        self._store = Store(
            hass, 1, f"{DOMAIN}_session_metrics.{entry_id}", serialize_in_event_loop=True
        )
        self._data = {"active": None, "pending": [], "completed": {}, "months": {}}
        self._dirty = False

    async def async_load(self):
        if (data := await self._store.async_load()) is not None:
            self._data = data
            # Existing 0.4.x curves have no simultaneous grid measurements.
            self._data.setdefault("months", {})

    async def async_save(self):
        if self._dirty:
            await self._store.async_save(self._take_snapshot())

    def _take_snapshot(self):
        self._dirty = False
        return self._data

    def _schedule_save(self):
        # HA moves a delayed save back on every call. Keep the first deadline
        # and serialize the latest data when that deadline arrives.
        if self._dirty:
            return
        self._dirty = True
        self._store.async_delay_save(self._take_snapshot, SAVE_INTERVAL_SECONDS)

    def snapshot(self, wallbox, options, now):
        meter = wallbox.get("meter")
        value = measurement(meter.get("meterValue")) if isinstance(meter, dict) else None
        return read_sample(self._hass, options, now, value, power_kw(wallbox))

    def observe(self, wallbox, configs, requested_phases, *, now=None,
                poll_interval=DEFAULT_ACTIVE_INTERVAL, sample=None, interrupted=False):
        now = int(time.time()) if now is None else now
        self.sample = sample or self.snapshot(wallbox, {}, now)
        self.session = None
        if interrupted:
            self._previous = None
        active = wallbox.get("sessionActive")
        if type(active) is not bool:
            self._previous = None
            self.balance = periods(self._data["months"], now)
            return

        # Keep the 90-second gap rule for normal sampling. Leave room for
        # request latency when the configured interval itself is longer.
        max_gap = max(MAX_SAMPLE_GAP_SECONDS, 1.5 * poll_interval)
        curve = self._data["active"]
        if not active:
            if curve is not None:
                account(curve, self._data["months"], self._previous, self.sample, max_gap)
                curve["end"] = now
                if now > curve["points"][-1][0]:
                    _accumulate(curve, [now, None, None, None], max_gap)
                self._data["pending"] = [*self._data["pending"], curve][-MAX_CURVES:]
                self._data["active"] = None
                self._schedule_save()
            self._previous = None
            self.balance = periods(self._data["months"], now)
            return

        if curve is None:
            curve = {
                "start": now, "end": None, "points": [], "charging_s": 0,
                "paused_s": 0, "kw_seconds": 0.0, "peak_kw": None,
                "meter_start": None, "observed_energy_kwh": None,
            }
            self._data["active"] = curve

        account(curve, self._data["months"], self._previous, self.sample, max_gap)
        self._previous = self.sample
        self.session = summarize(curve["energy"])
        self.balance = periods(self._data["months"], now)
        meter = wallbox.get("meter")
        meter = meter if isinstance(meter, dict) else {}
        meter_value = measurement(meter.get("meterValue"))
        if meter_value is not None:
            if curve["meter_start"] is None:
                curve["meter_start"] = meter_value
            delta = meter_value - curve["meter_start"]
            curve["observed_energy_kwh"] = round(delta / 1_000_000, 3) if delta >= 0 else None
        measured = power_kw(wallbox)
        measured_kw = round(max(0, measured), 3) if measured is not None else None
        current = current_from_configs(configs)
        phases = requested_phases or PHASE_COUNTS.get(wallbox.get("phaseUsed"))
        target_kw = None
        if current == 0:
            target_kw = 0
        elif current is not None and phases is not None:
            target_kw = round(current * phases * NOMINAL_VOLTAGE / 1_000_000, 3)

        phase_measurements = phase_currents(wallbox)
        active_phases = (
            sum(current_ma > 500 for current_ma in phase_measurements.values())
            if phase_measurements else None
        )
        _accumulate(curve, [now, measured_kw, target_kw, active_phases], max_gap)
        self._schedule_save()

    def match_completed(self, sessions):
        """Associate stored samples with the wallbox session that contains them."""
        completed = self._data["completed"]
        pending = []
        changed = False
        for curve in self._data["pending"]:
            last = next(
                (point[0] for point in reversed(curve["points"]) if point[1] is not None),
                curve["start"],
            )
            match = next(
                (str(session["id"]) for session in sessions
                 if session.get("id") is not None
                 and (start := _timestamp(session.get("start"))) is not None
                 and (end := _timestamp(session.get("end"))) is not None
                 and start <= curve["start"] + 30
                 and end >= last - 30
                 and 0 <= curve["end"] - end + 30 <= 150),
                None,
            )
            if match is None:
                pending.append(curve)
                continue
            if match not in completed or len(completed[match]["points"]) < len(curve["points"]):
                record = next(row for row in sessions if str(row.get("id")) == match)
                reconcile(curve, self._data["months"], record)
                completed[match] = curve
            changed = True

        if changed:
            self.balance = periods(self._data["months"], self.sample.time if self.sample else time.time())
            self._data["pending"] = pending
            self._data["completed"] = dict(list(completed.items())[-MAX_CURVES:])
            self._schedule_save()
        return changed

    @property
    def attributes(self):
        return {
            "active_curve": _public_curve(active) if (active := self._data["active"]) else None,
            "completed_curves": {
                session_id: _public_curve(curve)
                for session_id, curve in self._data["completed"].items()
            },
        }
