"""Small RFCOMM connection worker shared by the Linux controller and tests."""

import socket
import struct
import time

SOL_BLUETOOTH, BT_SECURITY, BT_SECURITY_MEDIUM = 274, 4, 2


def connect_rfcomm(address, channel, search_seconds, result):
    """Connect with retries; report terminal setup/connect errors through ``result``.

    Socket creation and option setup errors are terminal because retrying cannot repair a
    missing Bluetooth socket family or a denied socket operation. Connection errors are retried
    until the search deadline, preserving the controller's existing behavior.
    """
    try:
        end = time.time() + search_seconds
        while time.time() < end:
            try:
                sock = socket.socket(socket.AF_BLUETOOTH, socket.SOCK_STREAM, socket.BTPROTO_RFCOMM)
            except OSError as error:
                result["last_error"] = f"socket creation failed: {error}"
                return

            try:
                sock.setsockopt(SOL_BLUETOOTH, BT_SECURITY, struct.pack("BB", BT_SECURITY_MEDIUM, 0))
                sock.settimeout(40)
            except OSError as error:
                result["last_error"] = f"socket setup failed: {error}"
                sock.close()
                return

            try:
                sock.connect((address, channel))
                result["sock"] = sock
                return
            except OSError as error:
                result["last_error"] = f"connect failed: {error}"
                print(f"  connect failed ({error}); retrying...")
                sock.close()
                time.sleep(1)
    finally:
        result["done"] = True
