import unittest
from unittest.mock import patch

import rfcomm


class FakeSocket:
    def __init__(self, connect_errors=(), setup_error=None):
        self.connect_errors = list(connect_errors)
        self.setup_error = setup_error
        self.closed = False

    def setsockopt(self, *_args):
        if self.setup_error:
            raise self.setup_error

    def settimeout(self, _timeout):
        pass

    def connect(self, _address):
        if self.connect_errors:
            raise self.connect_errors.pop(0)

    def close(self):
        self.closed = True


class ConnectRfcommTests(unittest.TestCase):
    def bluetooth_socket_constants(self):
        return (
            patch.object(rfcomm.socket, "AF_BLUETOOTH", 31, create=True),
            patch.object(rfcomm.socket, "BTPROTO_RFCOMM", 3, create=True),
        )

    def test_socket_creation_error_is_terminal_and_reported(self):
        result = {}
        family, protocol = self.bluetooth_socket_constants()
        with family, protocol, patch.object(
            rfcomm.socket, "socket", side_effect=OSError("Address family not supported")
        ):
            rfcomm.connect_rfcomm("00:11:22:33:44:55", 4, 30, result)

        self.assertTrue(result["done"])
        self.assertIn("socket creation failed: Address family not supported", result["last_error"])

    def test_socket_setup_error_closes_socket_and_is_terminal(self):
        sock = FakeSocket(setup_error=OSError("Operation not permitted"))
        result = {}
        family, protocol = self.bluetooth_socket_constants()
        with family, protocol, patch.object(rfcomm.socket, "socket", return_value=sock):
            rfcomm.connect_rfcomm("00:11:22:33:44:55", 4, 30, result)

        self.assertTrue(result["done"])
        self.assertTrue(sock.closed)
        self.assertIn("socket setup failed: Operation not permitted", result["last_error"])

    def test_connect_errors_retry_until_connection_succeeds(self):
        first = FakeSocket(connect_errors=[OSError("not ready")])
        second = FakeSocket()
        result = {}
        family, protocol = self.bluetooth_socket_constants()
        with family, protocol, patch.object(rfcomm.socket, "socket", side_effect=[first, second]), patch.object(
            rfcomm.time, "sleep"
        ):
            rfcomm.connect_rfcomm("00:11:22:33:44:55", 4, 30, result)

        self.assertTrue(result["done"])
        self.assertTrue(first.closed)
        self.assertIs(result["sock"], second)


if __name__ == "__main__":
    unittest.main()
