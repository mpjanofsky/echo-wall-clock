import importlib
import contextlib
import io
import json
from pathlib import Path
import signal
import sys
import tempfile
import types
import unittest
from unittest.mock import Mock

import agt


def import_pi_echo_without_system_dbus():
    dbus = types.ModuleType("dbus")
    dbus.DBusException = type("DBusException", (Exception,), {})
    dbus.Interface = lambda *args, **kwargs: None
    dbus.SystemBus = lambda *args, **kwargs: None
    dbus.UInt16 = int
    service = types.ModuleType("dbus.service")
    class ServiceObject:
        def __init__(self, *_args, **_kwargs):
            pass

    service.Object = ServiceObject
    service.method = lambda *args, **kwargs: lambda fn: fn
    dbus.service = service
    mainloop = types.ModuleType("dbus.mainloop")
    glib = types.ModuleType("dbus.mainloop.glib")
    glib.DBusGMainLoop = lambda **kwargs: None
    repository = types.ModuleType("gi.repository")
    repository.GLib = types.SimpleNamespace()
    gi = types.ModuleType("gi")
    gi.repository = repository
    modules = {
        "dbus": dbus,
        "dbus.service": service,
        "dbus.mainloop": mainloop,
        "dbus.mainloop.glib": glib,
        "gi": gi,
        "gi.repository": repository,
    }
    replaced_names = (*modules, "pi_echo")
    original_modules = {name: sys.modules[name] for name in replaced_names if name in sys.modules}
    sys.modules.update(modules)
    try:
        sys.modules.pop("pi_echo", None)
        return importlib.import_module("pi_echo")
    finally:
        # Keep real dependencies imported by pi_echo, including zoneinfo on Python 3.9.
        for name in replaced_names:
            sys.modules.pop(name, None)
        sys.modules.update(original_modules)


pi_echo = import_pi_echo_without_system_dbus()


class PeriodicTimeSyncTests(unittest.TestCase):
    def test_syncs_immediately_once_then_on_monotonic_interval(self):
        monotonic = [100.0]
        timestamps = iter(["2026-01-01T12:00:00-05:00", "2026-01-01T12:30:00-05:00"])
        sent = []
        sync = pi_echo.PeriodicTimeSync(
            interval=1800,
            send=lambda timestamp, periodic: sent.append((timestamp, periodic)),
            now_iso=lambda: next(timestamps),
            monotonic=lambda: monotonic[0],
        )

        self.assertFalse(sync.poll())
        self.assertTrue(sync.on_discovery())
        self.assertFalse(sync.on_discovery())
        monotonic[0] += 1799
        self.assertFalse(sync.poll())
        monotonic[0] += 1
        self.assertTrue(sync.poll())
        self.assertEqual(sent, [
            ("2026-01-01T12:00:00-05:00", False),
            ("2026-01-01T12:30:00-05:00", True),
        ])

    def test_rejects_nonpositive_nonfinite_interval_and_no_sync_conflict(self):
        for value in ("0", "-1", "nan", "inf"):
            with self.subTest(value=value), contextlib.redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit):
                    pi_echo.parse_args(["--address", "00:11:22:33:44:55", "--sync-every", value])
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            pi_echo.parse_args([
                "--address", "00:11:22:33:44:55", "--listen", "0",
                "--sync-every", "1800", "--no-sync"
            ])

    def test_periodic_mode_can_run_in_a_finite_or_persistent_session(self):
        args = pi_echo.parse_args(["--address", "00:11:22:33:44:55", "--sync-every", "1800"])
        self.assertEqual(args.listen, 30)
        args = pi_echo.parse_args([
            "--address", "00:11:22:33:44:55", "--listen", "0", "--sync-every", "1800"
        ])
        self.assertEqual(args.sync_every, 1800)

    def test_invalid_time_zone_is_rejected_during_argument_parsing(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            pi_echo.parse_args(["--address", "00:11:22:33:44:55", "--tz", "Not/AZone"])

    def test_zero_listen_means_unbounded_session(self):
        args = pi_echo.parse_args(["--address", "00:11:22:33:44:55", "--listen", "0"])
        self.assertEqual(args.listen, 0)

    def test_persistent_mode_times_out_if_discovery_never_arrives(self):
        self.assertFalse(pi_echo.discovery_timed_out(False, 130.0, 129.9))
        self.assertTrue(pi_echo.discovery_timed_out(False, 130.0, 130.0))
        self.assertFalse(pi_echo.discovery_timed_out(True, 130.0, 140.0))
        self.assertFalse(pi_echo.discovery_timed_out(False, None, 140.0))

    def test_default_listen_and_one_time_sync_remain_unchanged(self):
        args = pi_echo.parse_args(["--address", "00:11:22:33:44:55"])
        self.assertEqual(args.listen, 30)
        self.assertIsNone(args.sync_every)
        self.assertFalse(args.no_sync)

    def test_only_checksum_valid_discovery_response_is_accepted(self):
        response = {"namespace": "Alexa.Discovery", "name": "Discover.Response"}
        self.assertTrue(pi_echo.is_valid_discovery_response(agt.CMD, agt.ERR, True, response))
        self.assertFalse(pi_echo.is_valid_discovery_response(agt.CMD, agt.ERR, False, response))
        self.assertFalse(pi_echo.is_valid_discovery_response(agt.CMD, 1, True, response))
        self.assertFalse(pi_echo.is_valid_discovery_response(agt.CMD, agt.ERR, True, {"name": "Discover.Response"}))

    def test_logger_opens_only_for_an_event_and_records_readable_timeinfo(self):
        with tempfile.TemporaryDirectory() as directory:
            logger = pi_echo.JsonlLogger(directory)
            self.assertEqual(list(Path(directory).iterdir()), [])
            logger("timeinfo", timestamp="2026-01-01T12:30:00-05:00", periodic=True)
            logger.close()
            rows = [json.loads(line) for line in logger.path.read_text().splitlines()]
            self.assertEqual(rows[0]["kind"], "timeinfo")
            self.assertEqual(rows[0]["timestamp"], "2026-01-01T12:30:00-05:00")
            self.assertTrue(rows[0]["periodic"])

    def test_bluez_proxy_follows_well_known_name_owner(self):
        class Bus:
            def get_object(self, bus_name, object_path, **kwargs):
                return bus_name, object_path, kwargs

        self.assertEqual(
            pi_echo.bluez_object(Bus(), "/org/bluez/hci0"),
            ("org.bluez", "/org/bluez/hci0", {"follow_name_owner_changes": True}),
        )

    def test_callbacks_reject_foreign_devices_before_accepting_or_taking_fd(self):
        expected = "/org/bluez/hci0/dev_00_11_22_33_44_55"
        foreign = "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF"
        agent = pi_echo.Agent.__new__(pi_echo.Agent)
        agent.expected_device_path = expected
        for callback, arguments in (
            (agent.RequestConfirmation, (foreign, 123456)),
            (agent.RequestAuthorization, (foreign,)),
            (agent.AuthorizeService, (foreign, "00001101-0000-1000-8000-00805f9b34fb")),
        ):
            with self.subTest(callback=callback.__name__), self.assertRaises(pi_echo.DeviceRejected):
                callback(*arguments)

        profile = pi_echo.SppProfile.__new__(pi_echo.SppProfile)
        profile.expected_device_path = expected
        class ForeignFd:
            def take(self):
                raise AssertionError("foreign file descriptor must not be taken")

        with self.assertRaises(pi_echo.DeviceRejected):
            profile.NewConnection(foreign, ForeignFd(), {})

    def test_address_is_validated_and_normalized_before_use(self):
        args = pi_echo.parse_args([
            "--address", "aa:bb:cc:dd:ee:ff", "--listen", "0"
        ])
        self.assertEqual(args.address, "AA:BB:CC:DD:EE:FF")
        self.assertEqual(
            pi_echo.device_path_for_address(args.address),
            "/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF",
        )
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
            pi_echo.parse_args(["--address", "not-a-mac"])

    def test_pairing_window_restores_pairable_and_unregisters_after_failure(self):
        calls = []

        class Manager:
            def RegisterAgent(self, path, capability):
                calls.append(("register", path, capability))

            def RequestDefaultAgent(self, path):
                calls.append(("default", path))

            def UnregisterAgent(self, path):
                calls.append(("unregister", path))

        class Properties:
            def Get(self, interface, name):
                self.assertion = (interface, name)
                return False

            def Set(self, interface, name, value):
                calls.append(("set", interface, name, value))

        with self.assertRaisesRegex(RuntimeError, "connection failed"):
            with pi_echo.pairing_window(Manager(), Properties(), "/piecho/agent"):
                calls.append(("connect",))
                raise RuntimeError("connection failed")
        self.assertEqual([call[0] for call in calls], [
            "register", "default", "set", "connect", "unregister", "set"
        ])
        self.assertEqual(calls[-1], ("set", "org.bluez.Adapter1", "Pairable", False))

    def test_pairing_window_unregisters_even_if_pairable_restore_fails(self):
        calls = []

        class Manager:
            def RegisterAgent(self, *_args):
                calls.append("register")

            def RequestDefaultAgent(self, *_args):
                calls.append("default")

            def UnregisterAgent(self, *_args):
                calls.append("unregister")

        class Properties:
            def Get(self, *_args):
                return False

            def Set(self, _interface, _name, value):
                calls.append(value)
                if value is False:
                    raise pi_echo.dbus.DBusException("adapter disappeared")

        with contextlib.redirect_stdout(io.StringIO()):
            with pi_echo.pairing_window(Manager(), Properties(), "/piecho/agent"):
                pass
        self.assertIn("unregister", calls)
        self.assertEqual(calls[-1], False)

    def test_sigterm_unwinds_the_pairing_window(self):
        manager = Mock()
        properties = Mock()
        properties.Get.return_value = False
        handler = signal.signal(signal.SIGTERM, pi_echo.stop_on_sigterm)
        try:
            with self.assertRaises(SystemExit) as stopped:
                with pi_echo.pairing_window(manager, properties, "/piecho/agent"):
                    signal.raise_signal(signal.SIGTERM)
        finally:
            signal.signal(signal.SIGTERM, handler)
        self.assertEqual(stopped.exception.code, 0)
        manager.UnregisterAgent.assert_called_once_with("/piecho/agent")
        properties.Set.assert_called_with("org.bluez.Adapter1", "Pairable", False)


if __name__ == "__main__":
    unittest.main()
