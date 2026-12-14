#!/usr/bin/env python3
"""Act as the Echo toward the real Wall Clock, from Linux/BlueZ (the Pi).

    sudo python3 pi_echo.py --address XX:XX:XX:XX:XX:XX [--listen 30]

Finds the clock (it must be flashing amber unless already paired here),
pairs with Just Works, opens RFCOMM channel 4, sends the exact Discover a
real Echo sends, and logs/decodes everything the clock says back.
"""

import argparse
from contextlib import contextmanager
import json
import math
import os
import re
import signal
import socket
import threading
import random
import time
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
from pathlib import Path

import dbus
import dbus.service
from dbus.mainloop.glib import DBusGMainLoop
from gi.repository import GLib

import agt
import rfcomm

BLUEZ = "org.bluez"
AGENT_PATH = "/piecho/agent"
DATA_CHANNEL = 4
LOG_DIR = Path(__file__).parent / "logs"
DISCOVERY_TIMEOUT = 30.0


def stop_on_sigterm(_signum, _frame):
    raise SystemExit(0)


def parse_finite_seconds(value):
    try:
        seconds = float(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError("must be a number of seconds") from e
    if not math.isfinite(seconds) or seconds <= 0:
        raise argparse.ArgumentTypeError("must be a positive finite number of seconds")
    return seconds


def parse_listen_seconds(value):
    try:
        seconds = float(value)
    except ValueError as e:
        raise argparse.ArgumentTypeError("must be a number of seconds") from e
    if not math.isfinite(seconds) or seconds < 0:
        raise argparse.ArgumentTypeError("must be a non-negative finite number of seconds")
    return seconds


def normalize_bluetooth_address(value):
    if not re.fullmatch(r"(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}", value):
        raise argparse.ArgumentTypeError("must be a Bluetooth address in XX:XX:XX:XX:XX:XX form")
    return value.upper()


def device_path_for_address(address):
    return f"/org/bluez/hci0/dev_{address.replace(':', '_')}"


def parse_args(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--address", required=True, type=normalize_bluetooth_address,
                   help="the clock's Bluetooth address")
    p.add_argument("--listen", type=parse_listen_seconds, default=30,
                   help="seconds to listen; use 0 to stay connected until the clock disconnects")
    p.add_argument("--search", type=parse_finite_seconds, default=60,
                   help="seconds to keep trying to connect")
    p.add_argument("--fresh", action="store_true", help="forget any existing pairing first, like a new Echo")
    p.add_argument("--tz", default="America/New_York", help="time zone for timeinfo / timer end times")
    p.add_argument("--no-sync", action="store_true", help="don't send timeinfo after discovery")
    p.add_argument("--sync-every", type=parse_finite_seconds, metavar="SECONDS",
                   help="repeat timeinfo at this interval in seconds (for example, 1800)")
    p.add_argument("--timer", type=float, action="append", default=[], help="start a timer of N minutes (repeatable)")
    p.add_argument("--cancel", action="append", default=[], help="cancel a timer by token (repeatable)")
    p.add_argument("--control", help="FIFO path; each line written to it runs as a step (interactive tests)")
    p.add_argument("--step", action="append", default=[], metavar="SECS:ACTION",
                   help="scripted action SECS after discovery (see run_step); repeatable")
    p.add_argument("--state", action="append", default=[], metavar="SECS:NAME=VALUE",
                   help="send a StateUpdate SECS after discovery, e.g. 65:timers=active (repeatable)")
    args = p.parse_args(argv)
    if args.sync_every is not None and args.no_sync:
        p.error("--sync-every cannot be combined with --no-sync")
    try:
        ZoneInfo(args.tz)
    except ZoneInfoNotFoundError as e:
        p.error(f"invalid time zone {args.tz!r}: {e}")
    return args


class PeriodicTimeSync:
    """Send one time update after discovery, then at monotonic intervals."""

    def __init__(self, interval, send, now_iso, monotonic, enabled=True):
        self.interval = interval
        self.send = send
        self.now_iso = now_iso
        self.monotonic = monotonic
        self.enabled = enabled
        self.discovered = False
        self.next_sync = None

    def on_discovery(self):
        if self.discovered:
            return False
        self.discovered = True
        if self.enabled:
            self.send(self.now_iso(), False)
            if self.interval is not None:
                self.next_sync = self.monotonic() + self.interval
        return True

    def poll(self):
        if self.next_sync is None or self.monotonic() < self.next_sync:
            return False
        self.send(self.now_iso(), True)
        self.next_sync = self.monotonic() + self.interval
        return True


class DeviceRejected(dbus.DBusException):
    _dbus_error_name = "org.bluez.Error.Rejected"


def reject_unpaired_device(device, expected_path):
    if str(device) != expected_path:
        raise DeviceRejected("Only the configured clock is authorized")


@contextmanager
def pairing_window(agent_manager, adapter_props, agent_path):
    """Temporarily install the clock-only agent and make the adapter pairable."""
    previous_pairable = adapter_props.Get("org.bluez.Adapter1", "Pairable")
    registered = False
    restore_pairable = False
    try:
        agent_manager.RegisterAgent(agent_path, "NoInputNoOutput")
        registered = True
        agent_manager.RequestDefaultAgent(agent_path)
        if not previous_pairable:
            restore_pairable = True
            adapter_props.Set("org.bluez.Adapter1", "Pairable", True)
        yield
    finally:
        try:
            if registered:
                try:
                    agent_manager.UnregisterAgent(agent_path)
                except dbus.DBusException as e:
                    print(f"Could not unregister temporary pairing agent: {e}")
        finally:
            if restore_pairable:
                try:
                    adapter_props.Set("org.bluez.Adapter1", "Pairable", previous_pairable)
                except dbus.DBusException as e:
                    print(f"Could not restore adapter Pairable setting: {e}")


class JsonlLogger:
    """Create a log only when the first event is emitted."""

    def __init__(self, directory):
        self.directory = Path(directory)
        self.path = None
        self._file = None
        self._lock = threading.Lock()

    def __call__(self, kind, **data):
        with self._lock:
            if self._file is None:
                self.directory.mkdir(exist_ok=True)
                self.path = self.directory / f"{datetime.now():%Y%m%d-%H%M%S}-piecho.jsonl"
                self._file = self.path.open("a")
            self._file.write(json.dumps({"t": time.time(), "kind": kind, **data}, default=str) + "\n")
            self._file.flush()

    def close(self):
        with self._lock:
            if self._file is not None:
                self._file.close()
                self._file = None


def bluez_object(bus, path):
    return bus.get_object(BLUEZ, path, follow_name_owner_changes=True)


def is_valid_discovery_response(cmd, err, checksum_ok, message):
    return (cmd == agt.CMD and err == agt.ERR and checksum_ok
            and message.get("namespace") == "Alexa.Discovery"
            and message.get("name") == "Discover.Response")


def discovery_timed_out(discovered, deadline, now):
    return not discovered and deadline is not None and now >= deadline


class Agent(dbus.service.Object):
    def __init__(self, bus, path, expected_device_path):
        super().__init__(bus, path)
        self.expected_device_path = expected_device_path

    @dbus.service.method("org.bluez.Agent1", in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, passkey):
        reject_unpaired_device(device, self.expected_device_path)
        print(f"[agent] confirm {passkey:06d} -> accept")

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="")
    def RequestAuthorization(self, device):
        reject_unpaired_device(device, self.expected_device_path)
        pass

    @dbus.service.method("org.bluez.Agent1", in_signature="os", out_signature="")
    def AuthorizeService(self, device, uuid):
        reject_unpaired_device(device, self.expected_device_path)
        pass

    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Cancel(self):
        print("[agent] cancel")

    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Release(self):
        pass


class SppProfile(dbus.service.Object):
    """Just logs it if the clock opens our SPP channel when calling back."""

    def __init__(self, bus, path, log, expected_device_path):
        super().__init__(bus, path)
        self.log = log
        self.expected_device_path = expected_device_path

    @dbus.service.method("org.bluez.Profile1", in_signature="oha{sv}", out_signature="")
    def NewConnection(self, device, fd, props):
        reject_unpaired_device(device, self.expected_device_path)
        sock = socket.socket(fileno=fd.take())
        sock.setblocking(True)
        print(f"\n[SPP] clock opened our serial port: {device}")
        self.log("spp_inbound", device=str(device))

        def reader():
            while True:
                try:
                    data = sock.recv(4096)
                except OSError:
                    break
                if not data:
                    break
                print(f"[SPP] << {data.hex(' ')}")
                self.log("spp_rx", data=data.hex(" "))
        threading.Thread(target=reader, daemon=True).start()

    @dbus.service.method("org.bluez.Profile1", in_signature="o", out_signature="")
    def RequestDisconnection(self, device):
        pass

    @dbus.service.method("org.bluez.Profile1", in_signature="", out_signature="")
    def Release(self):
        pass


def run_until(loop_ctx, predicate, timeout):
    end = time.time() + timeout
    while time.time() < end and not predicate():
        loop_ctx.iteration(False)
        time.sleep(0.05)
    return predicate()


def ensure_paired(bus, address, timeout):
    ctx = GLib.MainContext.default()
    address = normalize_bluetooth_address(address)
    dev_path = device_path_for_address(address)
    adapter = dbus.Interface(bluez_object(bus, "/org/bluez/hci0"), "org.bluez.Adapter1")
    props = lambda path: dbus.Interface(bluez_object(bus, path), "org.freedesktop.DBus.Properties")

    def known():
        try:
            props(dev_path).Get("org.bluez.Device1", "Address")
            return True
        except dbus.DBusException:
            return False

    if known() and props(dev_path).Get("org.bluez.Device1", "Paired"):
        print("Already paired.")
        return dev_path

    print(f"Searching for {address} (clock should be flashing amber)...")
    try:
        adapter.SetDiscoveryFilter({"Transport": "bredr"})
    except dbus.DBusException:
        pass
    adapter.StartDiscovery()
    found = run_until(ctx, known, timeout)
    adapter.StopDiscovery()
    if not found:
        raise SystemExit("Clock not found. Is it flashing amber?")

    print("Pairing...")
    result = {}
    dbus.Interface(bluez_object(bus, dev_path), "org.bluez.Device1").Pair(
        reply_handler=lambda: result.setdefault("ok", True),
        error_handler=lambda e: result.setdefault("err", str(e)),
        timeout=60,
    )
    run_until(ctx, lambda: result, 65)
    if "err" in result and "AlreadyExists" not in result["err"]:
        raise SystemExit(f"Pairing failed: {result['err']}")
    props(dev_path).Set("org.bluez.Device1", "Trusted", True)
    print("Paired.")
    return dev_path


def main():
    args = parse_args()
    zone = ZoneInfo(args.tz)
    expected_device_path = device_path_for_address(args.address)
    log = JsonlLogger(LOG_DIR)

    DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    agent = Agent(bus, AGENT_PATH, expected_device_path)
    mgr = dbus.Interface(bluez_object(bus, "/org/bluez"), "org.bluez.AgentManager1")

    # Real Echos are always connectable: after pairing the clock calls back (SDP search for SPP 0x1101).
    adapter_props = dbus.Interface(bluez_object(bus, "/org/bluez/hci0"), "org.freedesktop.DBus.Properties")
    adapter_props.Set("org.bluez.Adapter1", "Connectable", True)
    spp = SppProfile(bus, "/piecho/spp", log, expected_device_path)
    dbus.Interface(bluez_object(bus, "/org/bluez"), "org.bluez.ProfileManager1").RegisterProfile(
        "/piecho/spp", "00001101-0000-1000-8000-00805f9b34fb",
        {"Name": "Serial Port", "Role": "server", "Channel": dbus.UInt16(1),
         "RequireAuthentication": False, "RequireAuthorization": False})
    print("Pi is connectable and offers SPP (0x1101) on RFCOMM 1.")

    if args.fresh:
        try:
            adapter = dbus.Interface(bluez_object(bus, "/org/bluez/hci0"), "org.bluez.Adapter1")
            adapter.RemoveDevice(expected_device_path)
            print("Removed old pairing.")
        except dbus.DBusException:
            pass

    # Like the Echo: one connection that pairs (SSP Just Works) and opens RFCOMM straight away.
    # connect() runs in a thread so the GLib loop can service the pairing agent meanwhile.
    print(f"Connecting RFCOMM channel {DATA_CHANNEL} with encryption (clock must be flashing)...")
    result = {}
    ctx = GLib.MainContext.default()
    with pairing_window(mgr, adapter_props, AGENT_PATH):
        threading.Thread(
            target=rfcomm.connect_rfcomm,
            args=(args.address, DATA_CHANNEL, args.search, result),
            daemon=True,
        ).start()
        while "sock" not in result and "done" not in result:
            ctx.iteration(False)
            time.sleep(0.02)
        if "sock" not in result:
            raise SystemExit(f"Could not connect: {result.get('last_error', 'search timed out')}")
        sock = result["sock"]
    print("Connected (paired + encrypted).")
    log("connect", channel=DATA_CHANNEL)

    framer, deframer = agt.Framer(), agt.Deframer()
    frame = framer.frame(agt.discover())
    print(f">> Discover: {frame.hex(' ')}")
    sock.sendall(frame)
    log("tx", what="Alexa.Discovery.Discover", data=frame.hex(" "))

    def now_iso():
        return datetime.now(zone).isoformat(timespec="seconds")

    def send(what, payload):
        frame = framer.frame(payload)
        sock.sendall(frame)
        print(f"{datetime.now():%H:%M:%S} >> {what}: {frame.hex(' ')}")
        log("tx", what=what, data=frame.hex(" "))

    def send_timeinfo(timestamp, periodic):
        send(f"timeinfo {timestamp}", agt.state_update({"timeinfo": timestamp}))
        log("timeinfo", timestamp=timestamp, periodic=periodic)

    time_sync = PeriodicTimeSync(
        args.sync_every, send_timeinfo, now_iso, time.monotonic, enabled=not args.no_sync
    )

    # Follow-up directives, in the order a real Echo sends them once Discover.Response arrives.
    followups = []
    if not args.no_sync:
        followups.append(lambda: send("ClearIndicator", agt.directive("Notifications", "ClearIndicator")))
    for minutes in args.timer:
        def set_timer(minutes=minutes):
            token = str(random.randint(10**9, 4 * 10**9))
            end = (datetime.now(zone) + timedelta(minutes=minutes)).isoformat(timespec="seconds")
            send(f"SetAlert TIMER {minutes} min (token {token}, ends {end})", agt.set_alert(token, "TIMER", end))
        followups.append(set_timer)
    for token in args.cancel:
        followups.append(lambda token=token: send(f"DeleteAlert {token}", agt.delete_alert(token)))

    # Scripted steps, relative to discovery. SECS:ACTION where ACTION is one of
    #   state:NAME=VALUE | timer:LABEL:MIN | alarm:LABEL:MIN | reminder:LABEL:MIN | delete:LABEL
    #   indicator:on | indicator:off
    # (--state SECS:NAME=VALUE is shorthand for SECS:state:NAME=VALUE.)
    tokens = {}

    def run_step(action):
        kind, _, rest = action.partition(":")
        if kind == "state":
            name, value = rest.split("=", 1)
            send(f"StateUpdate {name}={value}", agt.state_update({name: value}))
        elif kind in ("timer", "alarm", "reminder"):
            label, minutes = rest.split(":")
            token = tokens.setdefault(label, str(random.randint(10**9, 4 * 10**9)))
            ends = (datetime.now(zone) + timedelta(minutes=float(minutes))).isoformat(timespec="seconds")
            send(f"SetAlert {kind.upper()} '{label}' {minutes} min (token {token}, ends {ends})",
                 agt.set_alert(token, kind.upper(), ends))
        elif kind == "delete":
            send(f"DeleteAlert '{rest}' (token {tokens[rest]})", agt.delete_alert(tokens[rest]))
        elif action == "sync":
            send_timeinfo(now_iso(), False)
        elif action == "indicator:on":
            send("SetIndicator persistVisualIndicator=true", agt.set_indicator())
        elif action == "indicator:off":
            send("ClearIndicator", agt.clear_indicator())
        else:
            raise SystemExit(f"unknown step {action!r}")

    delayed, scheduled = [], []
    for spec in args.state:
        delay, kv = spec.split(":", 1)
        delayed.append((float(delay), "state:" + kv))
    for spec in args.step:
        delay, action = spec.split(":", 1)
        delayed.append((float(delay), action))

    # Interactive control: each line written to the FIFO is run as a step (e.g. "timer:A:3").
    control = None
    if args.control:
        if not os.path.exists(args.control):
            os.mkfifo(args.control)
        control = os.open(args.control, os.O_RDONLY | os.O_NONBLOCK)
        print(f"Control FIFO: {args.control}")
    pending = b""

    sock.settimeout(0.5)
    frames = 0
    t0 = time.monotonic()
    end = t0 + args.listen if args.listen else None
    discovery_deadline = t0 + DISCOVERY_TIMEOUT if args.listen == 0 else None
    while end is None or time.monotonic() < end:
        ctx.iteration(False)
        if discovery_timed_out(time_sync.discovered, discovery_deadline, time.monotonic()):
            print(f"No valid Discover.Response within {DISCOVERY_TIMEOUT:g}s; reconnecting.")
            break
        time_sync.poll()
        if control is not None:
            try:
                chunk = os.read(control, 4096)
            except BlockingIOError:
                chunk = b""
            pending += chunk
            while b"\n" in pending:
                line, pending = pending.split(b"\n", 1)
                line = line.decode().strip()
                if line:
                    print(f"   [command] {line}")
                    try:
                        run_step(line)
                    except (SystemExit, KeyError, ValueError) as e:
                        print(f"   [command failed] {e}")
        while scheduled and scheduled[0][0] <= time.monotonic():
            t, action = scheduled.pop(0)
            print(f"   [step +{t - t0:.0f}s]")
            run_step(action)
        try:
            data = sock.recv(4096)
        except socket.timeout:
            continue
        except OSError as e:
            print(f"socket error: {e}")
            break
        if not data:
            print("!! clock closed the connection")
            log("closed")
            break
        print(f"<< {len(data)} bytes: {data.hex(' ')}")
        log("rx_raw", data=data.hex(" "))
        for cmd, err, seq, payload, ok in deframer.feed(data):
            frames += 1
            msg = agt.decode_message(payload)
            print(f"<< frame seq={seq} checksum={'ok' if ok else 'BAD'}")
            print("   " + json.dumps(msg, indent=2).replace("\n", "\n   "))
            log("rx_frame", seq=seq, checksum_ok=ok, payload=payload.hex(" "), decoded=msg)
            if is_valid_discovery_response(cmd, err, ok, msg) and time_sync.on_discovery():
                discovery_deadline = None
                if not args.no_sync:
                    time.sleep(0.3)
                for f in followups:
                    f()
                    time.sleep(0.3)
                followups = []
                t0 = time.monotonic()
                scheduled = sorted((t0 + d, a) for d, a in delayed)
    sock.close()
    log.close()
    if log.path:
        print(f"\n{frames} frame(s). Log: {log.path}")
    else:
        print(f"\n{frames} frame(s). No log events.")


if __name__ == "__main__":
    signal.signal(signal.SIGTERM, stop_on_sigterm)
    main()
