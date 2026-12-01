# Contributing

The most useful contribution is a report from different hardware or firmware. Please open an issue with:

- Clock firmware version (`firmwareVersion` in its `Discover.Response`), and the model on the back.
- Your Bluetooth adapter and OS/BlueZ version.
- What you sent, what the clock did, and the log lines (`logs/*.jsonl`), with the serial number,
  device token and Bluetooth addresses removed.

Open questions are listed in [PROTOCOL.md §7](PROTOCOL.md). Do not post Amazon's proprietary code or
firmware. Keep descriptions to what you observed on your own device.

## Running the automated checks

The protocol and simulator tests use Python's standard `unittest` runner:

```sh
python3 -m unittest discover -s tests -v
```

Renderer parity also runs with `python3 tests/test_parity.py` and needs Node.js on `PATH`;
without Node.js, unittest discovery skips only that parity test. CI installs the current Node.js
LTS and requires parity to run. CI runs the suite on Python 3.9 and the latest stable Python, and
requires at least 90% combined branch coverage for `agt.py` and `clocksim.py` on the latest Python.
Coverage.py is pinned in `requirements-test.txt` and installed only for that newest Python job, so
its Python floor does not affect the Python 3.9 compatibility run.

Maintainers can find the tag, verification, and recovery steps in [Releasing](docs/releasing.md).
