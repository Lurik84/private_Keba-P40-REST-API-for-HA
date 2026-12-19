"""Offline checks for grid normalization, solar allocation and persistent tariffs."""

from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch
from zoneinfo import ZoneInfo

from homeassistant.util import dt as dt_util

from custom_components.keba_p40.energy import (
    Sample,
    account,
    grid_watts,
    periods,
    reconcile,
    summarize,
)
from custom_components.keba_p40.session_metrics import KebaSessionMetrics


def read(at=1_789_000_000, meter=10_000_000, power=3000, grid=1000, dkv=30, feed=8):
    return Sample(at, meter, power, grid, "sensor.main", True, dkv, feed)


class MeterTests(unittest.TestCase):
    def test_import_and_export(self):
        for grid, solar, bought, pct in (
            (-800, 3000, 0, 100),
            (0, 3000, 0, 100),
            (1000, 2000, 1000, 66.7),
            (3000, 0, 3000, 0),
            (6000, 0, 3000, 0),
        ):
            self.assertEqual(
                read(grid=grid).live, {"pv_w": solar, "grid_w": bought, "pv_percent": pct}
            )

    def test_no_percentage_at_zero_and_no_guessing(self):
        self.assertEqual(read(power=0).live, {"pv_w": 0, "grid_w": 0, "pv_percent": None})
        for sample in [read(power=None), read(grid=None), read(power=-10)]:
            self.assertTrue(all(x is None for x in sample.live.values()))

    def test_units_sign_and_freshness(self):
        def state(value, unit, age=0):
            return SimpleNamespace(
                state=value,
                attributes={"unit_of_measurement": unit},
                last_reported=datetime.fromtimestamp(1000 - age, UTC),
            )

        for unit, value in (("mW", "1200000"), ("W", "1200"), ("kW", "1.2"), ("MW", "0.0012")):
            self.assertEqual(grid_watts(state(value, unit), True, 1000), 1200)
            self.assertEqual(grid_watts(state(value, unit), False, 1000), -1200)
        for invalid in [
            None,
            state("0", "kWh"),
            state("unavailable", "W"),
            state("unknown", "W"),
            state("inf", "W"),
            state("nan", "W"),
            state("1", "W", 91),
            state("1", "W", -10),
        ]:
            self.assertIsNone(grid_watts(invalid, True, 1000))


class AllocationTests(unittest.TestCase):
    def setUp(self):
        self.curve = {"start": read().time}
        self.months = {}
        self.before = None

    def add(self, sample):
        account(self.curve, self.months, self.before, sample, 90)
        self.before = sample
        return summarize(self.curve["energy"])

    def test_meter_energy_not_rectangular_power_estimate(self):
        self.add(read())
        e = self.add(read(at=read().time + 60, meter=10_045_000))
        self.assertEqual((e["pv_kwh"], e["grid_kwh"], e["total_kwh"]), (0.03, 0.015, 0.045))
        self.assertEqual(e["benefit_eur"], 0.0066)

    def test_power_weighted_share(self):
        self.add(read(power=3000, grid=0))
        e = self.add(read(at=read().time + 60, power=9000, grid=9000, meter=10_100_000))
        self.assertEqual(e["pv_percent"], 25)
        self.assertEqual(e["pv_kwh"], 0.025)

    def test_tariff_change_does_not_reprice_previous_intervals(self):
        start = read(grid=-500)
        self.add(start)
        second = replace(start, time=start.time + 60, meter=start.meter + 50000, dkv=35, feed=7)
        self.add(second)
        result = self.add(replace(second, time=second.time + 60, meter=second.meter + 50000))
        self.assertEqual(result["dkv_eur"], 0.0325)
        self.assertEqual(result["feed_eur"], 0.0075)
        self.assertEqual(result["benefit_eur"], 0.025)
        self.assertEqual(len(result["tariffs"]), 2)

    def test_example_ten_solar_kwh_without_cent_rounding_per_sample(self):
        for index in range(201):
            result = self.add(
                read(at=read().time + 60 * index, meter=read().meter + 50000 * index, grid=0)
            )
        self.assertEqual(result["pv_kwh"], 10)
        self.assertEqual(result["dkv_eur"], 3)
        self.assertEqual(result["feed_eur"], 0.8)
        self.assertEqual(result["benefit_eur"], 2.20)

    def test_missing_and_zero_tariffs_are_distinct(self):
        first = read(grid=0, dkv=None)
        self.add(first)
        new = replace(first, time=first.time + 60, meter=10_050_000, dkv=0)
        e = self.add(new)
        self.assertIsNone(e["benefit_eur"])
        e = self.add(replace(new, time=new.time + 60, meter=10_100_000))
        self.assertEqual(e["unpriced_pv_kwh"], 0.05)
        self.assertEqual(e["benefit_eur"], -0.004)

    def test_year_boundary_in_ha_timezone(self):
        berlin = ZoneInfo("Europe/Berlin")
        at = int(datetime(2026, 12, 31, 23, 59, 45, tzinfo=berlin).timestamp())
        with patch.object(dt_util, "DEFAULT_TIME_ZONE", berlin):
            self.add(read(at=at, grid=-1))
            self.add(read(at=at + 60, grid=-1, meter=10_040_000))
            data = periods(self.months, at + 60)
            self.assertEqual(data["month"], "2027-01")
            self.assertEqual(data["months"]["2026-12"]["pv_kwh"], 0.01)
            self.assertEqual(data["years"]["2027"]["pv_kwh"], 0.03)
            self.assertEqual(data["years"]["2026"]["benefit_eur"], 0.0022)

    def test_months_in_same_year_and_empty_next_month(self):
        at = int(datetime(2026, 2, 28, 23, 59, 30, tzinfo=UTC).timestamp())
        with patch.object(dt_util, "DEFAULT_TIME_ZONE", UTC):
            self.add(read(at=at))
            self.add(read(at=at + 60, meter=10_060_000))
            data = periods(self.months, at + 60 * 60 * 24 * 40)
            self.assertEqual(data["months"]["2026-04"]["total_kwh"], 0)
            self.assertEqual(data["years"]["2026"]["total_kwh"], 0.06)
            self.assertEqual(data["years"]["2026"]["pv_kwh"], 0.04)

    def test_missing_counter_resume_and_gap(self):
        first = read()
        self.add(first)
        self.add(replace(first, time=first.time + 15, meter=None))
        self.add(replace(first, time=first.time + 30, meter=10_025_000))
        e = self.add(replace(first, time=first.time + 240, meter=10_200_000))
        self.assertEqual(e["unknown_kwh"], 0.2)
        self.assertEqual(e["pv_kwh"], 0)
        self.assertIsNone(e["benefit_eur"])
        self.assertIsNone(e["pv_percent"])

    def test_changed_source_sign_or_missing_grid(self):
        for change in (
            {"source": "sensor.other"},
            {"import_positive": False},
            {"grid": None},
            {"power": None},
        ):
            curve = {}
            base = read()
            account(curve, {}, None, base, 90)
            account(
                curve, {}, base, replace(base, time=base.time + 15, meter=10_010_000, **change), 90
            )
            self.assertEqual(summarize(curve["energy"])["unknown_kwh"], 0.01)

    def test_meter_reset_and_duplicate(self):
        self.add(read())
        self.add(read(at=read().time + 15, meter=0))
        e = self.add(read(at=read().time + 30, meter=10_020_000))
        self.assertTrue(self.curve["meter_reset"])
        self.assertEqual(e["total_kwh"], 0.02)
        self.assertEqual(e["unknown_kwh"], 0.02)
        self.assertEqual(e, self.add(self.before))

    def test_implausible_counter_jump_never_generates_revenue(self):
        self.add(read(meter=0))
        e = self.add(read(at=read().time + 15, meter=98_000_000))
        self.assertTrue(self.curve["meter_mismatch"])
        self.assertEqual(e["total_kwh"], 0)
        self.assertIsNone(e["benefit_eur"])
        e = self.add(read(at=read().time + 30, meter=98_012_000))
        self.assertEqual(e["total_kwh"], 0.012)

    def test_history_reconciliation_is_idempotent(self):
        self.add(read())
        self.add(read(at=read().time + 60, meter=10_045_000))
        for _ in range(2):
            reconcile(self.curve, self.months, {"energy_kwh": 0.06})
        self.assertEqual(summarize(self.curve["energy"])["unknown_kwh"], 0.015)
        self.assertEqual(summarize(self.curve["energy"])["total_kwh"], 0.06)
        reconcile(self.curve, self.months, {"energy_kwh": 0.03})
        self.assertTrue(self.curve["meter_mismatch"])

    def test_grid_only_earns_no_pv_credit(self):
        self.add(read(grid=4000))
        e = self.add(read(at=read().time + 60, grid=4000, meter=10_050_000))
        self.assertEqual(e["benefit_eur"], 0)
        self.assertEqual(e["pv_percent"], 0)


class SessionTests(unittest.IsolatedAsyncioTestCase):
    def make_metrics(self):
        with patch("custom_components.keba_p40.session_metrics.Store"):
            metrics = KebaSessionMetrics(Mock(), "test")
        return metrics

    def observe(self, metrics, sample, active=True):
        box = {
            "sessionActive": active,
            "meter": {"meterValue": sample.meter, "totalActivePower": sample.power * 1000},
        }
        metrics.observe(box, [], 1, now=sample.time, sample=sample)

    async def test_old_store_and_restart(self):
        metrics = self.make_metrics()
        metrics._store.async_load = AsyncMock(
            return_value={"pending": [], "active": None, "completed": {}}
        )
        await metrics.async_load()
        base = read()
        self.observe(metrics, base)
        self.observe(metrics, replace(base, time=base.time + 60, meter=10_045_000))
        metrics._store.async_save = AsyncMock()
        await metrics.async_save()
        clone = self.make_metrics()
        clone._store.async_load = AsyncMock(
            return_value=metrics._store.async_save.call_args.args[0]
        )
        await clone.async_load()
        self.observe(clone, replace(base, time=base.time + 120, meter=10_090_000))
        self.assertEqual(clone.session["pv_kwh"], 0.03)
        self.assertEqual(clone.session["unknown_kwh"], 0.045)
        self.assertEqual(clone.session["benefit_eur"], 0.0066)

    async def test_failed_wallbox_read_breaks_assignment(self):
        metrics = self.make_metrics()
        base = read()
        self.observe(metrics, base)
        next_read = replace(base, time=base.time + 30, meter=10_030_000)
        metrics.observe(
            {"sessionActive": True}, [], 1, now=next_read.time, sample=next_read, interrupted=True
        )
        self.assertEqual(metrics.session["unknown_kwh"], 0.03)
        self.assertIsNone(metrics.session["benefit_eur"])

    async def test_close_then_match_without_double_count(self):
        metrics = self.make_metrics()
        base = read()
        self.observe(metrics, base)
        self.observe(metrics, replace(base, time=base.time + 60, meter=10_045_000, power=0), False)
        self.assertIsNone(metrics.session)
        row = {
            "id": 7,
            "energy_kwh": 0.06,
            "start": datetime.fromtimestamp(base.time - 60, UTC).isoformat(),
            "end": datetime.fromtimestamp(base.time + 60, UTC).isoformat(),
        }
        self.assertTrue(metrics.match_completed([row]))
        self.assertFalse(metrics.match_completed([row]))
        archived = metrics.attributes["completed_curves"]["7"]["energy"]
        self.assertEqual(archived["total_kwh"], 0.06)
        self.assertEqual(archived["pv_kwh"], 0.03)
        self.assertEqual(archived, metrics.balance["months"][metrics.balance["month"]])
        self.observe(metrics, replace(base, time=base.time + 200, meter=11_000_000))
        self.assertEqual(metrics.session["total_kwh"], 0)
