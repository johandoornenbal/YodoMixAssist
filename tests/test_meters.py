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
    def test_audio_unit_bundle(self):
        with tempfile.TemporaryDirectory() as work:
            au = Path(work) / "Meter.component"
            binary = au / "Contents/MacOS/Meter"
            binary.parent.mkdir(parents=True)
            binary.write_bytes(b"fixture")
            with patch.object(m, "installed_bundles", return_value=[au]):
                with self.assertRaisesRegex(ValueError, "No matching"):
                    m.bundle("Airwindows Meter")
                (au / "Contents/Info.plist").write_bytes(
                    m.plistlib.dumps({"CFBundleIdentifier": "com.airwindows.Meter"})
                )
                self.assertEqual(m.bundle("Airwindows Meter")[0], str(au))
            with patch.object(m, "installed_bundles", return_value=[Path(work) / "Airwindows Meter.vst"]):
                with self.assertRaisesRegex(ValueError, "Only VST2"):
                    m.bundle("Airwindows Meter")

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
        if tool == "get_time_selection":
            return dict(ret=[0, 0])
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

    async def run_trial(self, fail=False, planner=None):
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
            return await m.optimize(
                assist, self.bridge, self.state, "Michelangelo on master", self.targets, planner=planner
            )

    @unittest.skipUnless(os.getenv("METER_PROBE"), "set METER_PROBE to the built executable")
    async def test_command_render(self):
        names = []
        selection = [4.25, 41.5]

        async def bridge(tool, **kw):
            if tool == "get_time_selection":
                return dict(ret=selection)
            if tool == "get_project_length":
                return dict(ret=45)
            if tool == "render_project":
                self.assertEqual([kw["start_time"], kw["end_time"]], selection if selection[1] else [0, 30])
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
            self.name = "VST3: YodoPinkMeter (Doornenbal Audio)"
            answer = await assist.dispatch(
                dict(action="ask", prompt="OK. Can you read the meter plugin score on the master track?"),
                bridge,
                None,
            )
            self.assertIn("AVG tonal match  99.", answer["text"])
            self.assertIn("Time selection 4.250–41.500", answer["text"])
            selection[:] = [0, 0]
            result = await m.command(assist, bridge, "Read meter YodoPinkMeter", "ask")
            self.assertIn('"avg": 99.', result["text"])
            self.assertFalse(names[-1].exists())

    async def test_master_question(self):
        self.name = "VST3: YodoPinkMeter (Doornenbal Audio)"
        request = dict(action="ask", prompt="OK. Can you read the meter plugin score on the master track?")

        def no_planner(*args, **kw):
            self.fail("Meter request sent to general planner")

        with (
            patch.object(m, "METERS", m.ROOT / "meters"),
            patch.object(m, "learn") as learn,
            patch.object(m, "render") as render,
        ):

            def create(name):
                m.fx.save(
                    m.METERS / "yodopinkmeter.json", dict(name=name, stamp="bb4d573", outputs={"avg": {}})
                )

            learn.side_effect = create
            render.side_effect = [dict(values=[dict(avg=v)], seconds=20) for v in (85, 91)]
            for score in ("85.00", "91.00"):
                answer = await assist.dispatch(request, self.bridge, no_planner)
                self.assertIn(score + "/100", answer["text"])
                self.assertIn("master render", answer["text"])
            learn.assert_called_once_with(m.PINK)
            self.assertEqual(render.await_count, 2)

    async def test_teach_and_use_real_parameter(self):
        self.name = "VST3: Airwindows Meter (Airwindows)"

        async def bridge(tool, **kw):
            result = await self.bridge(tool, **kw)
            if tool == "get_fx_params":
                result["params"][1].update(name="Reading", display="76.5 %")
            return result

        await m.command(assist, bridge, "Teach master meter FX 1 parameter 2", "ask")
        answer = await m.command(assist, bridge, "Can you read the master meter score?", "ask")
        self.assertIn("76.5 %", answer["text"])
        self.assertIn("REAPER parameter", answer["text"])
        self.assertFalse(assist.UNDO.exists())

    async def test_choice_and_classifier(self):
        async def bridge(tool, **kw):
            if tool == "get_time_selection":
                return dict(ret=[0, 0])
            if tool == "track_fx_get_list":
                return dict(
                    fx=[
                        dict(name=name, index=i, enabled=True, offline=False)
                        for i, name in enumerate(("YodoPinkMeter", "Airwindows Meter"))
                    ]
                )
            if tool == "get_fx_params":
                self.assertEqual(kw["fx_index"], 1)
                return dict(fx_name="Airwindows Meter", params=[dict(index=0, name="Score", display="88")])
            return await self.bridge(tool, **kw)

        answer = await m.command(assist, bridge, "Read the master meter", "ask")
        self.assertIn("Choose one", answer["text"])
        answer = await assist.dispatch(
            dict(action="ask", prompt="How high is Airwindows Meter on my master?"),
            bridge,
            lambda *a, **kw: dict(intent="master_meter"),
        )
        self.assertIn("Score  88", answer["text"])
        self.assertFalse(m.master_question("What is a master meter?"))
        self.assertFalse(m.master_question("What does the master meter score mean?"))

    async def test_airwindows_learn_and_reuse(self):
        self.name = "Airwindows Meter"

        def create(name):
            self.assertEqual(name, "Airwindows Meter")
            m.fx.save(
                m.METERS / "airwindowsmeter.json",
                dict(
                    name=name,
                    stamp="v1",
                    parameters={},
                    outputs={
                        "ocr0": {"confidence": "experimental"},
                        "bar0": {"confidence": "validated level response"},
                    },
                ),
            )

        with (
            patch.object(m, "METERS", m.ROOT / "meters"),
            patch.object(m, "learn", side_effect=create) as learn,
            patch.object(m, "bundle", return_value=("meter.vst3", "v1")),
            patch.object(m, "render") as render,
        ):
            render.return_value = dict(values=[dict(ocr0=78, bar0=0.72)], seconds=30)
            result = await m.command(assist, self.bridge, "Can you read Airwindows Meter on master?", "ask")
            self.assertIn("ocr0", result["text"])
            self.assertIn("bar0", result["text"])
            await m.command(assist, self.bridge, "Teach master meter FX 1 output ocr0", "ask")
            render.return_value = dict(values=[dict(ocr0=87, bar0=0.93)], seconds=30)
            answer = await m.command(
                assist, self.bridge, "OK. Can you read the meter plugin score on the master track?", "ask"
            )
            self.assertIn("87", answer["text"])
            self.assertNotIn("bar0", answer["text"])
            learn.assert_called_once()

    async def test_learn_then_selection_without_vst3_prefix(self):
        self.name = "AU: Airwindows: Meter"

        async def bridge(tool, **kw):
            if tool == "get_time_selection":
                return dict(ret=[5, 12])
            return await self.bridge(tool, **kw)

        def create(name, region=None):
            profile = dict(
                name=name,
                method="Audio Unit + editor",
                stamp="v1",
                parameters={},
                anchors={},
                outputs={"ocr0": {"confidence": "experimental"}},
            )
            m.fx.save(m.METERS / (m.slug(name) + ".json"), profile)
            return profile

        with (
            patch.object(m, "METERS", m.ROOT / "meters"),
            patch.object(m, "learn", side_effect=create) as learn,
            patch.object(m, "bundle", return_value=("Meter.component", "v1")),
            patch.object(m, "render") as render,
        ):
            render.return_value = dict(values=[dict(ocr0=84)], seconds=7)
            result = await m.command(assist, bridge, "Learn meter Airwindows Meter", "ask")
            self.assertIn("airwindowsmeter.json", result["text"])
            for name in ("Airwindows Meter", "AU: Airwindows: Meter", "VST: Meter (airwindows)"):
                self.name = name
                answer = await assist.dispatch(
                    dict(action="ask", prompt="Give me the airwindows meter score for the timeselection."),
                    bridge,
                    None,
                )
                self.assertIn("84", answer["text"])
                self.assertIn("5.000–12.000", answer["text"])
            learn.assert_called_once()

    async def test_follow_up_score_routes_to_optimizer(self):
        path = m.ROOT / "Skills" / "Last meter reading.json"
        m.remember_reading(
            dict(self.state, analysis_range={}), m.PINK, {"avg": 80.58}, "render", {"avg": "/100"}
        )
        request = dict(
            action="ask",
            prompt="You tell me it is on 80.58/ So that is lower than 95%. "
            "Please improve this score using Michelangelo parameter changes (all on master)",
        )
        with (
            patch.object(m, "goal", return_value=self.targets[0]) as goal,
            patch.object(m, "optimize", return_value=dict(status="APPLIED")) as optimize,
        ):
            await assist.dispatch(request, self.bridge, None)
            self.assertEqual(goal.call_args.args[0], "YodoPinkMeter:avg=95..100")
            self.assertEqual(optimize.call_args.args[3], "Michelangelo on master")

            async def changed_selection(tool, **kw):
                if tool == "get_time_selection":
                    return dict(ret=[5, 12])
                return await self.bridge(tool, **kw)

            with self.assertRaisesRegex(ValueError, "current time selection"):
                await assist.dispatch(request, changed_selection, None)
            m.fx.save(path, dict(name="Airwindows Meter"))
            with self.assertRaisesRegex(ValueError, "no validated percentage objective"):
                await assist.dispatch(request, self.bridge, None)
            optimize.assert_awaited_once()

    async def test_codex_receives_trial_results_and_cannot_exceed_bounds(self):
        decisions = iter([(0, 0.01), (0, -0.01), (1, 0.2)])
        feedback = []

        def planner(prompt, tracks, *, meter_trial):
            feedback.append(list(meter_trial["trials"]))
            index, delta = next(decisions)
            return dict(parameter=index, delta=delta, summary="Test trial")

        answer = await self.run_trial(planner=planner)
        self.assertFalse(feedback[1][0]["accepted"])
        self.assertTrue(feedback[2][1]["accepted"])
        self.assertEqual(self.values, [0.49, 0.5])
        self.assertIn("outside the allowed list", answer["text"])
        await assist.rollback(self.bridge)
        self.assertEqual(self.values, [0.5, 0.5])

    async def test_reference_capture_match_and_reuse(self):
        import reference_eq as eq

        writes = []
        active_project = "Reference session"
        wide = False

        async def bridge(tool, **kw):
            if tool == "get_project_name":
                return dict(name=active_project)
            if tool == "get_all_tracks":
                rows = (await self.bridge(tool))["tracks"]
                rows[0]["fx_names"] = [self.name]
                return dict(tracks=rows)
            if tool == "get_time_selection":
                return dict(ret=[12, 24])
            if tool == "measure_tracks":
                self.assertEqual(kw, dict(track_indices=[0], spectrum=True, start_time=12, end_time=24))
                lufs = -18 if active_project == "Reference session" else -22
                slope = 70 if wide else 300
                color = 0 if active_project == "Reference session" else 7 - (0.5 - self.values[1]) * slope
                return dict(
                    tracks=[
                        dict(
                            track_index=0,
                            sample_peak_dbfs=-5,
                            rms_dbfs=-19,
                            integrated_lufs=lufs,
                            correlation=None,
                            bands=[
                                dict(hz=int(b), dbfs=-30 + color * (j - 3)) for j, b in enumerate(eq.BANDS)
                            ],
                        )
                    ]
                )
            if tool == "track_fx_set_param":
                writes.append((kw["param_index"], kw["value"]))
            reply = await self.bridge(tool, **kw)
            if tool == "get_fx_params":
                reply["params"][0]["name"] = "Low Freq Tweak"
                reply["params"][1]["name"] = "Band 1 Gain"
                if wide:
                    reply["params"][1]["display"] = f"{(self.values[1] - 0.5) * 24:.2f} dB"
            return reply

        capture = dict(action="capture_reference", reference="Lead Vocal", track=1)
        match = dict(capture, action="match_reference", processor="Michelangelo", calibrate_eq=False)
        with patch.object(eq, "REFERENCES", m.ROOT / "references"):
            await eq.handle(assist, capture, bridge)
            self.assertEqual(
                (await eq.handle(assist, dict(action="list_references"), None))["references"], ["lead vocal"]
            )
            active_project = "Target session"
            result = await eq.handle(assist, match, bridge)
            self.assertIn("Final tonal distance", result["text"])
            self.assertEqual(result["status"], "APPLIED")
            self.assertEqual(writes[0][0], 1)
            self.assertIn("listen +4.00 dB", result["text"])
            self.assertTrue(any("shape_delta" in file.read_text() for file in m.PROCESSORS.glob("*.json")))
            await assist.rollback(bridge)
            self.assertEqual(self.values, [0.5, 0.5])
            writes.clear()
            await eq.handle(assist, match, bridge)
            self.assertEqual(writes[0], (1, 0.48))
            await assist.rollback(bridge)
            writes.clear()
            calibrated = await eq.handle(assist, dict(match, calibrate_eq=True), bridge)
            self.assertEqual(writes[:2], [(1, 0.52), (1, 0.5)])
            self.assertIn("Saved 1 measured control responses", calibrated["text"])
            self.assertTrue(
                any('"calibration": true' in file.read_text() for file in m.PROCESSORS.glob("*.json"))
            )
            await assist.rollback(bridge)
            reused = await eq.handle(assist, dict(match, calibrate_eq=True), bridge)
            self.assertIn("0 unmeasured gain trials", reused["text"])

            await assist.rollback(bridge)
            wide = True
            self.name = "VST3: Michelangelo (Wide Test)"
            deeper = await eq.handle(assist, dict(match, calibrate_eq=True), bridge)
            self.assertEqual(deeper["status"], "APPLIED")
            self.assertLess(self.values[1], 0.47)
            await assist.rollback(bridge)
            self.assertEqual(self.values, [0.5, 0.5])

    async def test_temporary_reaeq_is_removed_and_guide_is_measured(self):
        import reference_eq as eq

        state = self.state
        chain = [self.name]
        state["tracks"][0]["fx_names"] = list(chain)
        state["analysis_range"] = {"start_time": 12, "end_time": 24}
        gain = 0

        async def bridge(tool, **kw):
            nonlocal gain
            if tool == "get_all_tracks":
                rows = (await self.bridge(tool))["tracks"]
                rows[0]["fx_names"] = list(chain)
                return dict(tracks=rows)
            if tool == "track_fx_add_by_name":
                self.assertEqual(kw["position"], 1)
                chain.append("VST: ReaEQ (Cockos)")
                return dict(fx_index=1)
            if tool == "track_fx_get_list":
                return dict(
                    fx=[dict(name=n, index=i, enabled=True, offline=False) for i, n in enumerate(chain)]
                )
            if tool == "get_fx_params":
                return dict(
                    fx_name=chain[1],
                    total=2,
                    truncated=False,
                    params=[
                        dict(index=0, name="Freq-Band 1", normalized=0.5, display="1 kHz", toggle=False),
                        dict(index=1, name="Gain-Band 1", normalized=0.5, display="0 dB", toggle=False),
                    ],
                )
            if tool == "set_fx_param":
                self.assertEqual(kw["fx_index"], 1)
                gain = eq.display_number(kw["value"])
                return dict(display=kw["value"])
            if tool == "track_fx_delete":
                self.assertEqual(kw["fx_index"], 1)
                chain.pop()
                return {}
            return await self.bridge(tool, **kw)

        goal = dict.fromkeys(eq.BANDS, 0)
        goal["1000"] = 3
        match = eq.Match(1, goal)

        async def observe(api, call, current):
            if gain:
                self.assertEqual(current["analysis_range"], state["analysis_range"])
            shape = dict.fromkeys(eq.BANDS, 0)
            shape["1000"] = gain
            return dict(values=[4 if gain == 0 else 1], shape=shape, peak=0.5, crest=10, correlation=None)

        with patch.object(match, "observe", side_effect=observe):
            guide, report = await eq.reaeq_probe(assist, bridge, state, match)
        self.assertIn("4.00 to 1.00", report)
        self.assertEqual(guide["correction_db"]["1000"], 3)
        self.assertEqual(chain, [self.name])
        self.assertFalse(assist.UNDO.exists())

        gain = 0
        with patch.object(
            match, "observe", side_effect=[await observe(None, None, state), ValueError("render failed")]
        ):
            with self.assertRaisesRegex(ValueError, "render failed"):
                await eq.reaeq_probe(assist, bridge, state, match)
        self.assertEqual(chain, [self.name])

        gain = 0
        with patch.object(match, "observe", side_effect=observe):
            guide, report = await eq.reaeq_probe(assist, bridge, state, match, keep=True)
        self.assertIn("ReaEQ kept", report)
        self.assertEqual(len(chain), 2)
        self.assertEqual((await assist.rollback(bridge))["status"], "RESTORED")
        self.assertEqual(chain, [self.name])
        self.assertFalse(assist.UNDO.exists())

    async def test_fx_availability_checks_reaper_without_codex(self):
        async def bridge(tool, **kw):
            if tool == "track_fx_get_list":
                self.assertEqual(kw, {"track_index": 0})
                return dict(fx=[dict(name=self.name, index=0, enabled=False, offline=False)])
            self.assertIn(tool, ("get_project_name", "get_all_tracks", "get_track"))
            return await self.bridge(tool, **kw)

        for prompt in (
            "Is Michelangelo loaded on Track 1?",
            "Can you check whether Michelangelo is loaded on track 1?",
        ):
            reply = await assist.dispatch(dict(action="ask", prompt=prompt), bridge, None)
            self.assertIn("Michelangelo (Test) / Bypassed", reply["text"])
            self.assertNotIn("absent", reply["text"])
        missing = await assist.dispatch(
            dict(action="ask", prompt="Is ReaEQ loaded on Track 1?"), bridge, None
        )
        self.assertIn("ReaEQ is absent", missing["text"])

    async def test_classification_receives_live_session_context(self):
        def planner(prompt, tracks, *, classify):
            self.assertTrue(classify)
            self.assertEqual(tracks[0]["index"], -1)
            self.assertEqual(tracks[0]["fx_names"], [self.name])
            return dict(intent="fx_inspect", answer="")

        reply = await assist.dispatch(
            dict(action="ask", prompt="Could you tell me what effects are running on the master?"),
            self.bridge,
            planner,
        )
        self.assertIn("Michelangelo (Test) / Enabled", reply["text"])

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
