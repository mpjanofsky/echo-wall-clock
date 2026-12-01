from pathlib import Path
import tempfile
import unittest
import xml.etree.ElementTree as ET

from clocksim import Timer, led_states, render_svg, write_scenes


class LedStateTests(unittest.TestCase):
    def test_countdown_thresholds(self):
        for seconds, count in [(0.1, 1), (59.1, 60), (60, 60), (61, 2), (3599, 60), (3600, 1)]:
            with self.subTest(seconds=seconds):
                self.assertEqual(
                    led_states([Timer(seconds)]),
                    ["lit"] * (count - 1) + ["lead"] + ["off"] * (60 - count),
                )

    def test_only_four_soonest_active_timers_show(self):
        timers = [Timer(600), Timer(0), Timer(-1), Timer(300), Timer(61),
                  Timer(90, paused=True), Timer(240), Timer(180)]
        states = led_states(timers)
        self.assertEqual(states[:7], ["lit", "lead", "off", "lead", "lead", "lead", "off"])
        self.assertEqual(states[7:], ["off"] * 53)

    def test_ringing_overrides_timer_display(self):
        self.assertEqual(led_states([Timer(3)], ringing=True), ["lit"] * 60)
        self.assertEqual(led_states([Timer(30, paused=True), Timer(0)]), ["off"] * 60)


class SvgTests(unittest.TestCase):
    def test_example_scenes_are_valid_svg(self):
        with tempfile.TemporaryDirectory() as directory:
            paths = [Path(path) for path in write_scenes(directory)]
            self.assertEqual({path.name for path in paths}, {
                "idle.svg", "one-timer.svg", "several-timers.svg", "paused.svg",
                "long-timer.svg", "final-minute.svg", "done.svg", "demo-loop.svg",
            })
            for path in paths:
                with self.subTest(scene=path.name):
                    self.assertEqual(ET.parse(path).getroot().tag, "{http://www.w3.org/2000/svg}svg")

    def test_ringing_animation_and_paused_preview(self):
        ringing = render_svg(ringing=True, animate=True)
        self.assertIn('<animate attributeName="opacity" values="0;1;0" dur="2s" repeatCount="5" fill="freeze"/>', ringing)
        paused = [Timer(150, paused=True)]
        self.assertEqual(render_svg(paused), render_svg())
        self.assertNotEqual(render_svg(paused, ghost_paused=True), render_svg())
