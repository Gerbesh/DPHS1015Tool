import unittest
import sqlite3
import tempfile
from contextlib import closing
from datetime import datetime, timedelta, timezone
from pathlib import Path

from dphs1015tool import calculate_window_drain, detect_charge_end, detect_charging_trend, init_measurements_db, insert_measurement, load_history_points, trend_key_for, typical_drain_rate


class DrainRateWindowTests(unittest.TestCase):
    def points(self, values, step_minutes=1):
        start = datetime(2026, 1, 1, tzinfo=timezone.utc)
        return [(start + timedelta(minutes=i * step_minutes), value) for i, value in enumerate(values)]

    def test_short_window_is_not_used(self):
        self.assertIsNone(calculate_window_drain(self.points([80, 80, 79, 79, 78, 78], 5)))

    def test_one_percent_sensor_wobble_is_ignored(self):
        values = ([78, 77, 78, 78, 77, 77] * 11)[:61]
        self.assertIsNone(calculate_window_drain(self.points(values)))

    def test_sustained_downward_trend_is_detected(self):
        values = [100 - (minute // 20) for minute in range(61)]
        rate = calculate_window_drain(self.points(values))
        self.assertIsNotNone(rate)
        self.assertGreater(rate, 2.0)
        self.assertLess(rate, 3.5)

    def test_upward_noise_is_not_drain(self):
        values = [77 + (minute // 20) for minute in range(61)]
        self.assertIsNone(calculate_window_drain(self.points(values)))

    def test_two_point_wobble_does_not_start_charging(self):
        self.assertFalse(detect_charging_trend(self.points([77,78,79,78,79,79])))

    def test_sustained_three_point_rise_starts_charging(self):
        self.assertTrue(detect_charging_trend(self.points([70,70,71,72,73,74])))

    def test_single_low_reading_does_not_end_charging(self):
        self.assertFalse(detect_charge_end(self.points([100,100,100,100,100,98]),100))

    def test_sustained_two_point_fall_ends_charging(self):
        self.assertTrue(detect_charge_end(self.points([100,100,99,98,98,98]),100))

    def test_trends_do_not_mix_physical_channels(self):
        self.assertEqual(trend_key_for("bluetooth-live","bluetooth"),trend_key_for("manual-bt-sync","bluetooth"))
        self.assertEqual(trend_key_for("radio-dongle","radio"),trend_key_for("radio-hid-battery","radio"))
        self.assertNotEqual(trend_key_for("bluetooth-live","bluetooth"),trend_key_for("radio-dongle","radio"))

    def test_sqlite_measurement_contains_calibration_fields(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path=Path(folder)/"measurements.db"
            init_measurements_db(db_path)
            stamp=datetime(2026,1,1,12,30,tzinfo=timezone.utc)
            insert_measurement("exact",77,"radio-dongle","radio",True,2.4,{"samples":[77,78,77]},stamp,db_path)
            with closing(sqlite3.connect(db_path)) as db:
                row=db.execute("SELECT recorded_at,measurement_type,battery_level,source,mode,is_exact,drain_rate,metadata_json,is_valid FROM battery_measurements").fetchone()
            self.assertEqual(row[:6],(stamp.isoformat(),"exact",77.0,"radio-dongle","radio",1))
            self.assertAlmostEqual(row[6],2.4)
            self.assertIn('"samples":[77,78,77]',row[7])
            self.assertEqual(row[8],1)

    def test_history_range_uses_only_valid_exact_rows(self):
        with tempfile.TemporaryDirectory() as folder:
            db_path=Path(folder)/"measurements.db";init_measurements_db(db_path)
            end=datetime(2026,1,2,12,tzinfo=timezone.utc)
            insert_measurement("exact",70,"radio-dongle","radio",True,2.0,recorded_at=end-timedelta(hours=13),db_path=db_path)
            insert_measurement("exact",80,"radio-dongle","radio",True,2.0,recorded_at=end-timedelta(hours=10),db_path=db_path)
            insert_measurement("estimate",85,"drain-model","radio",False,2.0,recorded_at=end-timedelta(hours=3),db_path=db_path)
            insert_measurement("exact",90,"radio-dongle","radio",True,2.0,recorded_at=end-timedelta(hours=2),db_path=db_path)
            with closing(sqlite3.connect(db_path)) as db:
                db.execute("UPDATE battery_measurements SET is_valid=0 WHERE battery_level=90");db.commit()
            points=load_history_points(12,db_path=db_path,reference_time=end)
            self.assertEqual([point["level"] for point in points],[80])
            self.assertAlmostEqual(points[0]["position"],2/12)




class TypicalRateTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.db = Path(self.folder.name) / "m.db"
        init_measurements_db(self.db)
        self.now = datetime(2026, 3, 1, tzinfo=timezone.utc)

    def session(self, start, levels, source="radio-dongle"):
        for minute, level in enumerate(levels):
            insert_measurement("exact", level, source, "radio", True, None,
                               recorded_at=start + timedelta(minutes=minute), db_path=self.db)

    def test_too_little_history_gives_no_rate(self):
        self.session(self.now - timedelta(days=1), [80 - m // 12 for m in range(60)])
        self.assertIsNone(typical_drain_rate(self.db, reference_time=self.now))

    def test_discharge_sessions_are_combined_and_charging_is_skipped(self):
        # Two 2-hour sessions at 6 %/h, one charging session, one Bluetooth session.
        for day in (2, 3):
            self.session(self.now - timedelta(days=day), [90 - m // 10 for m in range(121)])
        self.session(self.now - timedelta(days=4), [20 + m // 2 for m in range(121)])
        self.session(self.now - timedelta(days=5), [90 - m // 3 for m in range(121)], source="bluetooth-live")
        rate = typical_drain_rate(self.db, reference_time=self.now)
        self.assertIsNotNone(rate)
        self.assertAlmostEqual(rate, 6.0, delta=0.6)


if __name__ == "__main__":
    unittest.main()
