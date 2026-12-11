"""Record session measurements from the existing wallbox status updates."""

import time
from datetime import datetime
from math import isfinite

from homeassistant.helpers.storage import Store

from .const import DOMAIN, NOMINAL_VOLTAGE, PHASE_COUNTS

MAX_CURVES = 10
MAX_POINTS = 240
MAX_SAMPLE_GAP_SECONDS = 90
CHARGING_THRESHOLD_KW = 0.1


def measurement(value):
    if isinstance(value, (int, float)) and not isinstance(value, bool) and isfinite(value):
        return value
    return None


def phase_currents(wallbox):
    meter = wallbox.get("meter")
    if not isinstance(meter, dict):
        return {}
    return {
        line["socketPhase"]: current
        for line in meter.get("lines") or []
        if isinstance(line, dict) and line.get("socketPhase") in ("L1", "L2", "L3")
        and (current := measurement(line.get("current"))) is not None
    }


def _timestamp(value):
    try:
        return datetime.fromisoformat(value).timestamp()
    except (TypeError, ValueError, OverflowError):
        return None


def _accumulate(curve, sample):
    points = curve["points"]
    segment = 0
    if points:
        previous = points[-1]
        seconds = sample[0] - previous[0]
        segment = previous[4] + (seconds > MAX_SAMPLE_GAP_SECONDS)
        if 0 < seconds <= MAX_SAMPLE_GAP_SECONDS and previous[1] is not None:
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
        self._store = Store(
            hass, 1, f"{DOMAIN}_session_metrics.{entry_id}", serialize_in_event_loop=True
        )
        self._data = {"active": None, "pending": [], "completed": {}}
        self._dirty = False

    async def async_load(self):
        if (data := await self._store.async_load()) is not None:
            self._data = data

    async def async_save(self):
        if self._dirty:
            await self._store.async_save(self._data)

    def _schedule_save(self):
        self._dirty = True
        self._store.async_delay_save(lambda: self._data, 25)

    def observe(self, wallbox, configs, requested_phases, *, now=None):
        active = wallbox.get("sessionActive")
        if type(active) is not bool:
            return

        now = int(time.time()) if now is None else now
        curve = self._data["active"]
        if not active:
            if curve is not None:
                curve["end"] = now
                if now > curve["points"][-1][0]:
                    _accumulate(curve, [now, None, None, None])
                self._data["pending"] = [*self._data["pending"], curve][-MAX_CURVES:]
                self._data["active"] = None
                self._schedule_save()
            return

        if curve is None:
            curve = {
                "start": now, "end": None, "points": [], "charging_s": 0,
                "paused_s": 0, "kw_seconds": 0.0, "peak_kw": None,
                "meter_start": None, "observed_energy_kwh": None,
            }
            self._data["active"] = curve

        meter = wallbox.get("meter")
        meter = meter if isinstance(meter, dict) else {}
        meter_value = measurement(meter.get("meterValue"))
        if meter_value is not None:
            if curve["meter_start"] is None:
                curve["meter_start"] = meter_value
            delta = meter_value - curve["meter_start"]
            curve["observed_energy_kwh"] = round(delta / 1_000_000, 3) if delta >= 0 else None
        measured = measurement(meter.get("totalActivePower"))
        measured_kw = round(max(0, measured) / 1_000_000, 3) if measured is not None else None
        current = next(
            (config.get("value") for config in configs
             if isinstance(config, dict) and config.get("key") == "max_available_current"),
            None,
        )
        try:
            current = max(0, int(current))
        except (TypeError, ValueError, OverflowError):
            current = None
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
        _accumulate(curve, [now, measured_kw, target_kw, active_phases])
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
                completed[match] = curve
            changed = True

        if changed:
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
