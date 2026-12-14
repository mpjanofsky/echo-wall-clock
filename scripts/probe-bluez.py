"""Check the container's system-bus and RFCOMM access without changing the adapter."""
import socket
import struct

import dbus
from dbus.mainloop.glib import DBusGMainLoop

from rfcomm import BT_SECURITY, BT_SECURITY_MEDIUM, SOL_BLUETOOTH


DBusGMainLoop(set_as_default=True)
bus = dbus.SystemBus()
adapter = bus.get_object("org.bluez", "/org/bluez/hci0", follow_name_owner_changes=True)
props = dbus.Interface(adapter, "org.freedesktop.DBus.Properties")
if not props.Get("org.bluez.Adapter1", "Powered"):
    raise SystemExit("BlueZ adapter hci0 is off")
print("BlueZ hci0 is powered")

with socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM) as sock:
    sock.setsockopt(SOL_BLUETOOTH, BT_SECURITY, struct.pack("BB", BT_SECURITY_MEDIUM, 0))
print("Encrypted RFCOMM socket is available")
