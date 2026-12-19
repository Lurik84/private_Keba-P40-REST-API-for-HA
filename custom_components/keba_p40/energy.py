"""Estimate KEBA's PV share behind a common grid meter. No device I/O."""

from dataclasses import dataclass
from datetime import datetime
from math import isfinite

from homeassistant.util import dt as dt_util

from .const import (
    CONF_DKV_RATE,
    CONF_FEED_IN_RATE,
    CONF_GRID_IMPORT_POSITIVE,
    CONF_GRID_POWER,
    DEFAULT_FEED_IN_RATE,
)

MAX_GRID_AGE = 90
# Allow for meter quantization and timing jitter above the 22 kW profile.
MAX_POWER_W = 30_000
TOLERANCE_MWH = 10_000
POWER_SCALE = {"mW": 0.001, "W": 1, "kW": 1_000, "MW": 1_000_000}
MWH_PER_KWH = 1_000_000


def grid_watts(state, import_positive, now):
    """Use last_reported so repeated identical readings count as fresh."""
    if state is None or not -5 <= now - state.last_reported.timestamp() <= MAX_GRID_AGE:
        return None
    scale = POWER_SCALE.get(str(state.attributes.get("unit_of_measurement", "")).strip())
    if not scale:
        return None
    try:
        watts = float(state.state) * scale
    except (ValueError, TypeError, OverflowError):
        return None
    if not isfinite(watts):
        return None
    return watts if import_positive else -watts


@dataclass(frozen=True)
class Sample:
    time: int
    meter: int | None
    power: float | None
    grid: float | None
    source: str | None
    import_positive: bool
    dkv: float | None
    feed: float

    @property
    def pv(self):
        if self.power is None or self.power < 0:
            return None
        if not self.power:
            return 0
        if self.grid is None:
            return None
        # The house branch gets priority. The parallel wallbox uses the surplus.
        return self.power - min(self.power, max(self.grid, 0))

    @property
    def live(self):
        pv = self.pv
        return {
            "pv_w": round(pv, 1) if pv is not None else None,
            "grid_w": round(self.power - pv, 1) if pv is not None else None,
            "pv_percent": round(100 * pv / self.power, 1)
            if self.power and pv is not None
            else None,
        }


def read_sample(hass, options, now, meter, power_kw):
    source = options.get(CONF_GRID_POWER)
    positive = options.get(CONF_GRID_IMPORT_POSITIVE, True)
    state = hass.states.get(source) if source else None
    return Sample(
        now,
        round(meter) if meter is not None and meter >= 0 else None,
        power_kw * 1_000 if power_kw is not None else None,
        grid_watts(state, positive, now),
        source,
        positive,
        options.get(CONF_DKV_RATE),
        options.get(CONF_FEED_IN_RATE, DEFAULT_FEED_IN_RATE),
    )


def _month(timestamp):
    return datetime.fromtimestamp(timestamp, dt_util.DEFAULT_TIME_ZONE).strftime("%Y-%m")


def _add(book, tariff, solar, grid, unknown):
    # Integers in mWh. Each tariff has its own bucket to avoid re-pricing
    # earlier sessions and rounding every individual reading to cents.
    row = book.setdefault(tariff, [0, 0, 0])
    row[0] += solar
    row[1] += grid
    row[2] += unknown


def _post(books, months, date, tariff, solar, grid, unknown):
    _add(books, tariff, solar, grid, unknown)
    _add(months.setdefault(date, {}), tariff, solar, grid, unknown)


def _solar_fraction(before, after, max_gap):
    if (
        before is None
        or before.meter is None
        or not 0 < after.time - before.time <= max_gap
        or before.source != after.source
        or before.import_positive != after.import_positive
        or before.pv is None
        or after.pv is None
    ):
        return None
    total = before.power + after.power
    return (before.pv + after.pv) / total if total else None


def account(curve, months, before, after, max_gap):
    """Apportion the actual positive KEBA counter delta using both power readings."""
    book = curve.setdefault("energy", {})
    if after.meter is None:
        return
    last = curve.get("energy_meter")
    if last is not None and last > after.meter:
        # A transient zero must not make the entire lifetime counter chargeable.
        curve["meter_reset"] = True
        return
    curve["energy_meter"] = after.meter
    last_time = curve.get("energy_time")
    curve["energy_time"] = after.time
    if last is None or last == after.meter:
        return
    delta = after.meter - last
    if last_time is not None and delta > (
        MAX_POWER_W * max(0, after.time - last_time) / 3.6 + TOLERANCE_MWH
    ):
        # A first reading of zero followed by the lifetime counter is not
        # energy delivered during this interval. Let session history reconcile it.
        curve["meter_mismatch"] = True
        return
    fraction = _solar_fraction(before, after, max_gap)
    if fraction is None or before.meter != last:
        # A gap, restart or changed sensor must never produce a PV credit.
        _post(book, months, _month(after.time), "unknown", 0, 0, delta)
        return
    # A new rate takes effect from the first measurement with the new setting.
    tariff = f"{before.dkv if before.dkv is not None else '-'}|{before.feed}"
    first, second = _month(before.time), _month(after.time)
    if first != second:
        # At most one local month boundary fits into a valid sample interval.
        boundary = (
            datetime.fromtimestamp(after.time, dt_util.DEFAULT_TIME_ZONE)
            .replace(day=1, hour=0, minute=0, second=0, microsecond=0)
            .timestamp()
        )
        earlier = round(delta * (boundary - before.time) / (after.time - before.time))
        solar = round(earlier * fraction)
        _post(book, months, first, tariff, solar, earlier - solar, 0)
        delta -= earlier
    solar = round(delta * fraction)
    _post(book, months, second, tariff, solar, delta - solar, 0)


def reconcile(curve, months, session):
    """Show unobserved energy once the wallbox has finalized the session."""
    book = curve.get("energy")
    actual = session.get("energy_kwh")
    if book is None or actual is None:
        return
    remainder = round(actual * MWH_PER_KWH) - sum(sum(row) for row in book.values())
    # KEBA history is rounded to Wh.
    if remainder > 500:
        _post(book, months, _month(curve["start"]), "unknown", 0, 0, remainder)
    elif remainder < -500:
        curve["meter_mismatch"] = True


def summarize(book):
    """Calculate the benefit over export for PV energy with a configured DKV rate."""
    solar = grid = unknown = unpriced = 0
    reimbursement = forgone = 0.0
    tariffs = []
    for key, (pv, purchased, missing) in book.items():
        solar += pv
        grid += purchased
        unknown += missing
        if key == "unknown":
            continue
        dkv, feed = key.split("|")
        tariffs.append(
            {
                "dkv_ct": None if dkv == "-" else float(dkv),
                "feed_ct": float(feed),
                "pv_kwh": round(pv / MWH_PER_KWH, 6),
            }
        )
        if dkv == "-":
            unpriced += pv
        else:
            reimbursement += pv * float(dkv)
            forgone += pv * float(feed)
    total = solar + grid + unknown
    has_price = any(t["dkv_ct"] is not None for t in tariffs)

    def euros(amount):
        if not has_price:
            return None
        return round(amount / (MWH_PER_KWH * 100), 6)

    return {
        "pv_kwh": solar / MWH_PER_KWH,
        "grid_kwh": grid / MWH_PER_KWH,
        "unknown_kwh": unknown / MWH_PER_KWH,
        "total_kwh": total / MWH_PER_KWH,
        "unpriced_pv_kwh": unpriced / MWH_PER_KWH,
        "pv_percent": round(100 * solar / total, 1) if total and not unknown else None,
        "dkv_eur": euros(reimbursement),
        "feed_eur": euros(forgone),
        "benefit_eur": euros(reimbursement - forgone),
        "tariffs": tariffs,
    }


def periods(months, now):
    """Keep local monthly and annual totals independent of KEBA's history limit."""
    month = _month(now)
    annual = {month[:4]: {}}
    monthly = {month: summarize(months.get(month, {}))}
    for key, book in months.items():
        monthly[key] = summarize(book)
        year = annual.setdefault(key[:4], {})
        for tariff, values in book.items():
            _add(year, tariff, *values)
    yearly = {key: summarize(book) for key, book in annual.items()}
    return {
        "month": month,
        "year": month[:4],
        "months": {key: monthly[key] for key in sorted(monthly, reverse=True)[:24]},
        "years": {key: yearly[key] for key in sorted(yearly, reverse=True)},
    }
