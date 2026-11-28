import queue
import unittest
from datetime import timedelta
from unittest.mock import patch

import dphs1015tool as app


class FakeProbe:
    present = True
    scanned = True

    def __init__(self, q):
        self.q = q

    def start(self):
        pass

    def stop(self):
        pass


def link_report(state):
    """55 6B <state> <address> <name>, as sent by the dongle."""
    return bytes([0x55, 0x6B, state]) + bytes(6) + b"DP-HS-1015" + bytes(45)


class ConnectionTests(unittest.TestCase):
    def setUp(self):
        self.state = app.State()
        patches = [
            patch.object(app, "Probe", FakeProbe),
            patch.object(app, "load_state", lambda: self.state),
            patch.object(app, "save_state", lambda s: None),
            patch.object(app, "init_measurements_db", lambda *a, **k: None),
            patch.object(app, "insert_measurement", lambda *a, **k: None),
            patch.object(app, "history", lambda *a, **k: None),
            patch.object(app, "recover_hfp_service_if_needed", lambda: None),
            patch.object(app, "log", lambda msg: None),
            patch.object(app, "query_bt_connected", lambda: self.bt_connected),
            patch.object(app, "query_bt_battery", lambda: self.bt_battery),
            patch.object(app, "query_radio_battery_dongle", self.dongle),
            patch.object(app.Monitor, "_load_exact_history", lambda self: None),
            patch.object(app.threading, "Thread", NoThread),
        ]
        for item in patches:
            item.start()
            self.addCleanup(item.stop)
        self.bt_connected = False
        self.bt_battery = None
        self.answers = []
        self.calls = []

    def dongle(self, samples=3, per_sample_timeout=.75):
        self.calls.append(samples)
        answer = self.answers.pop(0) if self.answers else None
        if answer is None:
            raise TimeoutError("dongle GetBattVal did not answer")
        return answer

    def test_silent_dongle_keeps_the_headset_connected(self):
        monitor = app.Monitor()
        monitor.on_hid(0xFF90, link_report(0))
        for _ in range(5):
            monitor.radio_last_attempt = 0.0
            monitor.refresh()
        view = app.build_view(monitor.snap())
        self.assertTrue(view["connected"])
        self.assertEqual(view["mode_value"], "2.4G")
        self.assertEqual(view["dongle_value"], "Молчит")
        self.assertEqual(view["status_kind"], "estimate")

    def test_link_down_report_disconnects(self):
        monitor = app.Monitor()
        monitor.on_hid(0xFF90, link_report(0))
        monitor.on_hid(0xFF90, link_report(1))
        monitor.refresh()
        view = app.build_view(monitor.snap())
        self.assertFalse(view["connected"])
        self.assertEqual(view["status_kind"], "offline")

    def test_link_down_falls_back_to_bluetooth(self):
        monitor = app.Monitor()
        monitor.on_hid(0xFF90, link_report(0))
        self.bt_connected, self.bt_battery = True, 70
        monitor.on_hid(0xFF90, link_report(1))
        monitor.refresh()
        view = app.build_view(monitor.snap())
        self.assertTrue(view["connected"])
        self.assertEqual((view["mode_value"], view["level"], view["quality"]), ("Bluetooth", 70, "exact"))

    def test_dongle_answer_is_exact_and_proves_the_link(self):
        monitor = app.Monitor()
        self.answers = [64]
        monitor.refresh()
        view = app.build_view(monitor.snap())
        self.assertIs(monitor.radio_link, True)
        self.assertEqual((view["level"], view["quality"], view["dongle_value"]), (64, "exact", "Отвечает"))

    def test_radio_link_wins_over_a_parallel_bluetooth_connection(self):
        monitor = app.Monitor()
        self.bt_connected, self.bt_battery = True, 100
        monitor.on_hid(0xFF90, link_report(0))
        monitor.refresh()
        view = app.build_view(monitor.snap())
        self.assertEqual(view["mode_value"], "2.4G")
        self.assertEqual(view["bt_value"], "Подключён")

    def test_silent_dongle_is_probed_often_with_one_sample(self):
        monitor = app.Monitor()
        monitor.on_hid(0xFF90, link_report(0))  # forced sync: three samples
        monitor.radio_last_attempt = app.time.monotonic() - app.DONGLE_RETRY_SECONDS - 1
        monitor.refresh()
        monitor.refresh()  # inside the retry interval: no extra query
        self.assertEqual(self.calls, [3, 1])

    def test_link_state_survives_only_a_quick_restart(self):
        self.state.radio_link = True
        self.state.seen_time = (app.now_utc() - timedelta(seconds=30)).isoformat()
        self.assertIs(app.Monitor().radio_link, True)
        self.state.seen_time = (app.now_utc() - timedelta(hours=3)).isoformat()
        self.assertIsNone(app.Monitor().radio_link)

    def test_unplugged_dongle_clears_the_link(self):
        monitor = app.Monitor()
        monitor.on_hid(0xFF90, link_report(0))
        monitor.on_usb(False)
        self.assertIsNone(monitor.radio_link)
        self.assertFalse(monitor.headset_connected)


class NoThread:
    """Run 'background' work inline so tests stay deterministic."""
    def __init__(self, target=None, daemon=None, name=None):
        self.target = target

    def start(self):
        if self.target:
            self.target()


class ViewTextTests(unittest.TestCase):
    def test_remaining_time_wording(self):
        self.assertEqual(app.remaining_label(5, 10), "≈ 30 мин")
        self.assertEqual(app.remaining_label(87, 5.4), "≈ 16 ч")
        self.assertEqual(app.remaining_label(100, 1), "≈ 4 дн")


if __name__ == "__main__":
    unittest.main()
