"""Python and JavaScript renderers must agree on LED states and SVG output."""
import json
import os
import pathlib
import random
import shutil
import subprocess
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from clocksim import Timer, led_states, render_svg


def cases():
    rng = random.Random(1)
    boundaries = [1, 17, 59, 60, 61, 119, 120, 1200, 3599, 3600, 5400]
    for _ in range(300):
        timers = [
            {"remaining": rng.choice([*boundaries, rng.randint(1, 7200)]),
             "paused": rng.random() < 0.2}
            for _ in range(rng.randint(0, 5))
        ]
        yield {"t": timers, "ringing": rng.random() < 0.1}


class RendererParityTests(unittest.TestCase):
    @unittest.skipUnless(
        shutil.which("node") or os.environ.get("EWC_REQUIRE_NODE") == "1",
        "Node.js is required for renderer parity",
    )
    def test_led_states_and_svg_match_javascript(self):
        data = list(cases())
        js = """
            const simulator = require('./web/clocksim.js');
            const cases = JSON.parse(require('fs').readFileSync(0));
            console.log(JSON.stringify(cases.map(({t, ringing}) => [
                simulator.ledStates(t, ringing),
                simulator.renderSvg(t, {ringing, ghostPaused: true}),
            ])));
        """
        result = subprocess.run(
            ["node", "-e", js], input=json.dumps(data), cwd=ROOT,
            capture_output=True, text=True, check=True, timeout=30,
        )
        rendered = json.loads(result.stdout)
        self.assertEqual(len(rendered), len(data))
        for case, (states, svg) in zip(data, rendered):
            with self.subTest(case=case):
                timers = [Timer(**timer) for timer in case["t"]]
                ringing = case["ringing"]
                self.assertEqual(states, led_states(timers, ringing))
                expected = render_svg(timers, ringing=ringing, ghost_paused=True)
                expected = expected.replace("<!--leds-->", "").replace("<!--/leds-->", "")
                self.assertEqual(svg.split("\n", 1)[1], expected.split("\n", 1)[1])


if __name__ == "__main__":
    unittest.main()
