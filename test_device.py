import ctypes
import unittest
from unittest.mock import Mock, patch

import dphs1015tool as app


class DeviceTests(unittest.TestCase):
    def test_bluetooth_looks_for_connected_device_by_name(self):
        def populate(pointer, name, connected):
            info = ctypes.cast(pointer, ctypes.POINTER(app._BtDeviceInfo)).contents
            info.szName = name
            info.fConnected = connected
            return True

        devices = Mock()
        devices.BluetoothFindFirstDevice.side_effect = lambda _, info: (
            populate(info, "DP-HS-1015", False) and 1
        )

        def next_device(_, info):
            name, connected = next(matches, ("", False))
            return populate(info, name, connected) if name else False

        matches = iter([("Other device", True), ("dp-hs-1015", True)])
        devices.BluetoothFindNextDevice.side_effect = next_device
        with patch.object(app.ctypes, "WinDLL", return_value=devices):
            self.assertTrue(app.query_bt_connected())
        devices.BluetoothFindDeviceClose.assert_called_once_with(1)

    def test_missing_hid_interface_does_not_block_the_next_poll(self):
        with patch.object(app.hid, "enumerate", return_value=[]):
            for _ in range(2):
                with self.assertRaisesRegex(RuntimeError, "interface not found"):
                    app.query_radio_battery_dongle()

    def test_launcher_path_is_used_for_autostart(self):
        with patch.dict(app.os.environ, {"DPHS1015TOOL_LAUNCHER": r"D:\Apps Folder\DPHS1015Tool.exe"}):
            self.assertEqual(app.startup_cmd(), r'"D:\Apps Folder\DPHS1015Tool.exe" --background')


if __name__ == "__main__":
    unittest.main()
