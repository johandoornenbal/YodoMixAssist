import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import numpy as np
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "companion"))
import assist
import meters as m


class Calibration(unittest.TestCase):
    def test_scale(self):
        series = {str(n): n + 4 for n in (-36, -24, -18, -15, -12, -6)}
        field = m.evaluate(dict(series, repeat=-14))
        self.assertAlmostEqual(m.calibrated(field, -17), -21)
        with self.assertRaises(ValueError):
            m.calibrated(field, 100)
        self.assertFalse(m.evaluate(dict(series, repeat=0))["scale"])
        self.assertIsNone(m.evaluate(dict.fromkeys(series, 3)))

    def test_bar_discovery(self):
        images = {}
        for tag in ("-36", "-24", "-18", "-15", "-12", "-6", "repeat"):
            level = -18 if tag == "repeat" else int(tag)
            img = np.zeros((20, 140, 3), dtype=np.uint8)
            img[3:7, : (40 + level) * 4] = 255
            images[tag] = Image.fromarray(img)
        traces = m.bar_traces(images)
        self.assertAlmostEqual(m.trace_value(images["-18"], traces["bar0"]), 0.6)

    def test_visual(self):
        bar = np.zeros((20, 100, 3), dtype=np.uint8)
        bar[2:18, :45, :] = 255
        self.assertAlmostEqual(m.indicator(Image.fromarray(bar), ["bar", 0, 0, 1, 1]), 0.45)
        needle = np.zeros((100, 201, 3), dtype=np.uint8)
        needle[:, 99:102, :] = 255
        self.assertAlmostEqual(m.indicator(Image.fromarray(needle), ["needle", 0, 0, 1, 1]), 0, delta=0.03)
        sample = dict(frames=[{}], end=Image.fromarray(bar))
        anchors = {}
        with patch.object(m, "digits", return_value=[(0.1, 0.2, -18, "-18 dB")]):
            self.assertEqual(m.fields(sample, anchors=anchors), {"ocr0": -18})
        with patch.object(m, "digits", return_value=[(0.11, 0.2, -12, "-12"), (0.12, 0.2, -14, "-14")]):
            self.assertIsNone(m.fields(sample, anchors=anchors)["ocr0"])

    @unittest.skipUnless(os.getenv("METER_PROBE"), "set METER_PROBE to the built executable")
    def test_reference(self):
        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(m, "METERS", Path(tmp)),
            patch.object(m, "PROBE", Path(os.environ["METER_PROBE"])),
        ):
            profile = m.learn(m.PINK)
            samples = profile["outputs"]["avg"]["samples"]
            self.assertGreater(samples["pink"], 95)
            self.assertGreater(samples["pink"], samples["white"])
            target = m.goal(m.PINK, ["I prefer between 88 and 93 on YodoPinkMeter"])
            self.assertEqual((target["low"], target["high"]), (88, 93))

    def test_guards(self):
        targets = [dict(low=90, high=90), dict(low=-18, high=-18)]
        a = dict(values=[80, -18], correlation=0.7, crest=10, peak=0.7)
        b = dict(a, values=[87, -18])
        self.assertTrue(m.better(targets, a, b, a))
        for change in (dict(peak=1.1), dict(values=[89, -19]), dict(crest=8), dict(correlation=-0.1)):
            self.assertFalse(m.better(targets, a, dict(b, **change), a))


class Optimization(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        root = Path(temp.name)
        for obj, key, path in [
            (m, "ROOT", root),
            (m, "PROCESSORS", root / "processors"),
            (assist, "UNDO", root / "undo"),
        ]:
            self.enterContext(patch.object(obj, key, path))
        self.values = [0.5, 0.5]
        self.name = "VST3: Michelangelo (Test)"
        self.state = await assist.snapshot(self.bridge)
        self.targets = [dict(profile=dict(name=m.PINK), key="avg", low=82, high=82)]

    async def bridge(self, tool, **kw):
        track = dict(index=0, guid="A", name="A", volume_db=0, pan=0, muted=False, soloed=False)
        if tool == "get_project_name":
            return dict(name="test")
        if tool == "get_all_tracks":
            return dict(tracks=[track])
        if tool == "get_track":
            return dict(info=dict(track, guid="M", fx_names=[self.name]))
        if tool == "get_play_state":
            return dict(ret=0)
        if tool == "track_fx_get_list":
            return dict(fx=[dict(name=self.name, index=0, enabled=True, offline=False)])
        if tool == "get_fx_params":
            return dict(
                fx_name=self.name,
                total=2,
                truncated=False,
                params=[
                    dict(index=i, name="Gain" + str(i), normalized=v, toggle=False)
                    for i, v in enumerate(self.values)
                ],
            )
        if tool == "track_fx_get_param":
            return dict(min=0, max=1, value=self.values[kw["param_index"]])
        if tool == "track_fx_set_param":
            self.values[kw["param_index"]] = kw["value"]
            return dict(ret=True)
        raise AssertionError(tool)

    async def run_trial(self, fail=False):
        async def fake(*args):
            if fail and self.values != [0.5, 0.5]:
                raise ValueError("meter failed")
            return dict(
                values=[round(80 + 100 * (min(0.51, self.values[1]) - max(0.49, self.values[0])), 2)],
                correlation=0.7,
                peak=0.5,
                crest=12,
            )

        with patch.object(m, "render", fake):
            return await m.optimize(assist, self.bridge, self.state, "Michelangelo on master", self.targets)

    @unittest.skipUnless(os.getenv("METER_PROBE"), "set METER_PROBE to the built executable")
    async def test_command_render(self):
        names = []

        async def bridge(tool, **kw):
            if tool == "get_project_length":
                return dict(ret=45)
            if tool == "render_project":
                self.assertEqual(kw["end_time"], 30)
                self.assertTrue(kw["skip_postprocessing"])
                names.append(Path(kw["output_path"]))
                _, l, r = next(item for item in m.signals() if item[0] == "pink")
                m.write_wave(str(names[-1]), l, r)
                return dict(silent=False)
            return await self.bridge(tool, **kw)

        with patch.object(m, "PROBE", Path(os.environ["METER_PROBE"])), patch.object(m, "METERS", m.ROOT):
            with self.assertRaises(ValueError):
                await m.command(
                    assist, bridge, "Optimize Michelangelo on master using YodoPinkMeter=90", "preview"
                )
            self.assertFalse(names)
            m.learn(m.PINK)
            result = await m.command(assist, bridge, "Read meter YodoPinkMeter", "ask")
            self.assertIn('"avg": 99.', result["text"])
            self.assertFalse(names[-1].exists())

    async def test_group_undo(self):
        result = await self.run_trial()
        self.assertIn("reverted", result["text"])
        self.assertEqual(self.values, [0.49, 0.51])
        self.values[0] = 0.6
        with self.assertRaises(ValueError):
            await assist.rollback(self.bridge)
        self.assertEqual(self.values, [0.6, 0.51])
        self.values[0] = 0.49
        await assist.rollback(self.bridge)
        self.assertEqual(self.values, [0.5, 0.5])
        self.assertFalse(assist.UNDO.exists())

    async def test_failure_restores(self):
        with self.assertRaisesRegex(ValueError, "meter failed"):
            await self.run_trial(True)
        self.assertEqual(self.values, [0.5, 0.5])
        self.assertFalse(assist.UNDO.exists())


if __name__ == "__main__":
    unittest.main()
