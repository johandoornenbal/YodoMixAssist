"""Offline meter discovery. Local VST3 and macOS Audio Unit bundles."""

import hashlib
import io
import json
import math
import plistlib
from pathlib import Path
import re
import subprocess
import tempfile
import wave

import numpy as np
from PIL import Image
import fx_learning as fx

ROOT = fx.MEDIA / "YodoMixAssist"
METERS = ROOT / "Skills" / "Meters"
PROCESSORS = ROOT / "Skills" / "Processors"
PROBE = Path(__file__).with_name("MeterProbe")
PINK = "YodoPinkMeter"


def slug(name):
    key = "".join(fx.words(name))
    fx.check(key and len(key) <= 100, "Specify a meter name.")
    return key


def installed_bundles():
    for folder, suffix in (("VST3", ".vst3"), ("Components", ".component"), ("VST", ".vst")):
        for root in (Path.home() / "Library", Path("/Library")):
            yield from (root / "Audio/Plug-Ins" / folder).rglob("*" + suffix)


def matches_bundle(path, key):
    stem = "".join(fx.words(path.stem))
    if stem == key:
        return True
    if key != "airwindowsmeter" or stem != "meter":
        return False
    # A generic Meter.component may belong to another vendor.
    try:
        with (path / "Contents/Info.plist").open("rb") as source:
            info = plistlib.load(source)
    except (OSError, ValueError, plistlib.InvalidFileException):
        return False
    return "airwindows" in str(info.get("CFBundleIdentifier", "")).casefold() or any(
        "airwindows" in str(component.get("name", "")).casefold()
        for component in info.get("AudioComponents", [])
        if isinstance(component, dict)
    )


def bundle(name):
    key = slug(name)
    if key == slug(PINK):
        return "pink", "bb4d573"
    found = [p for p in installed_bundles() if matches_bundle(p, key)]
    paths = [p for p in found if p.suffix == ".vst3"] or [p for p in found if p.suffix == ".component"]
    if not paths:
        if found:
            raise ValueError(
                f"Only VST2 found for {name}: {found[0]}. MeterProbe needs the Audio Unit or VST3 version."
            )
        raise ValueError(
            f"No matching {name} bundle in the user or system Audio/Plug-Ins/VST3 or Components folders. Check the installed filename and format."
        )
    fx.check(
        len(paths) == 1, "Multiple matching meter bundles. Resolve duplicates: " + " / ".join(map(str, paths))
    )
    binary = paths[0] / "Contents/MacOS"
    stamp = hashlib.sha256()
    for path in sorted(binary.iterdir()):
        if path.is_file():
            with path.open("rb") as stream:
                stamp.update(hashlib.file_digest(stream, "sha256").digest())
    return str(paths[0]), stamp.hexdigest()


def signals():
    rate = 48000
    t = np.arange(rate * 2) / rate
    rng = np.random.default_rng(42)
    white = rng.normal(size=len(t))
    pink = np.fft.irfft(np.fft.rfft(white) / np.sqrt(np.maximum(1, np.arange(len(t) // 2 + 1))))
    sine = np.sin(2 * np.pi * 1000 * t)
    zero = np.zeros_like(t)

    def noise(x):
        return x * (0.05 / np.std(x))

    tone = sine * 10 ** (-18 / 20)
    yield "silence", zero, zero
    for level in (-36, -24, -18, -15, -12, -6):
        x = sine * 10 ** (level / 20)
        yield str(level), x, x
    yield "pink", noise(pink), noise(pink)
    yield "white", noise(white), noise(white)
    yield "left", tone, zero
    yield "right", zero, tone
    yield "inverse", tone, -tone
    pulse = zero.copy()
    pulse[::12000] = 0.5
    yield "transients", pulse, pulse
    yield "repeat", tone, tone
    yield "pink2", noise(pink), noise(pink)


def write_wave(path, left, right):
    with wave.open(str(path), "wb") as stream:
        stream.setparams((2, 2, 48000, 0, "NONE", ""))
        stream.writeframes((np.clip(np.column_stack((left, right)), -1, 1) * 32767).astype("<i2").tobytes())


def probe(plugin, audio, seconds=0):
    fx.check(PROBE.is_file(), "Build and install MeterProbe using build-sign-install-mac.sh.")
    with tempfile.TemporaryDirectory() as work:
        run = subprocess.run(
            [PROBE, plugin, audio, work],
            timeout=120 + seconds * 2,
            check=False,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        fx.check(
            run.returncode == 0,
            f"MeterProbe failed ({run.returncode}). Need stereo WAV and a single stereo effect.",
        )
        result = json.loads((Path(work) / "result.json").read_text())
        for frame in ("early", "end"):
            path = Path(work) / (frame + ".png")
            if path.exists():
                with Image.open(path) as image:
                    result[frame] = image.convert("RGB")
        return result


def digits(image):
    # Vision works locally on the probe's own editor bitmap, never the desktop.
    import Vision
    from Foundation import NSData

    data = io.BytesIO()
    image.save(data, format="PNG")
    content = NSData.dataWithBytes_length_(data.getvalue(), data.tell())
    request = Vision.VNRecognizeTextRequest.alloc().init()
    request.setUsesLanguageCorrection_(False)
    handler = Vision.VNImageRequestHandler.alloc().initWithData_options_(content, {})
    ok, _ = handler.performRequests_error_([request], None)
    if not ok:
        return []
    found = []
    for obs in request.results():
        candidate = obs.topCandidates_(1)[0]
        s = str(candidate.string()).replace("−", "-").replace(",", ".")
        values = re.findall(r"[-+]?\d+(?:\.\d+)?", s)
        if len(values) == 1 and candidate.confidence() >= 0.85:
            b = obs.boundingBox()
            found.append(
                (b.origin.x + b.size.width / 2, 1 - b.origin.y - b.size.height / 2, float(values[0]), s)
            )
    return found


def indicator(image, region):
    kind, x, y, w, h = region
    crop = np.asarray(
        image.crop(tuple(round(a * b) for a, b in zip((x, y, x + w, y + h), image.size * 2))), dtype=float
    )
    height, width = crop.shape[:2]
    fx.check(min(width, height) >= 5, "Select a larger indicator.")
    # Estimate the background from the corners, measure visible fill or ray.
    corners = crop[[0, 0, -1, -1], [0, -1, 0, -1]]
    bg = np.median(corners, axis=0)
    if kind == "bar":
        # A horizontal fill starts at the left, a vertical one at the bottom.
        bg = crop[height // 2, -1] if width > height else crop[0, width // 2]
    mask = np.linalg.norm(crop - bg, axis=2) > 65
    if kind == "bar":
        return float(np.mean(mask.mean(axis=int(width <= height)) > 0.45))
    angles = np.linspace(-1.45, 1.45, 301)
    radii = np.linspace(0.18, 0.83, 90)[:, None]
    u = ((1 + radii * np.sin(angles)) * (width - 1) / 2).astype(int)
    v = ((1 - radii * np.cos(angles)) * (height - 1)).astype(int)
    scores = mask[v, u].mean(axis=0)
    if scores.max() > 0.6 and (scores > 0.6).sum() < 35:
        return float(angles[scores.argmax()])
    return None


def fields(sample, region=None, anchors=None):
    if "frames" not in sample:
        return {"avg": sample.get("avg")}
    values = {}
    for key, p in sample["frames"][-1].items():
        match = re.fullmatch(r"\s*([-+]?\d+(?:\.\d+)?)\s*(?:dB(?:FS)?|LUFS|%|Hz)?\s*", p["display"], re.I)
        values[key] = float(match[1]) if match else p["value"]
    image = sample.get("end")
    if image is not None:
        if region:
            values[region[0]] = indicator(image, region)
        else:
            detected = digits(image)
            if anchors is not None:
                for x, y, value, label in detected:
                    hits = [
                        k for k, (a, b, _) in anchors.items() if abs(a - x) < 0.035 and abs(b - y) < 0.018
                    ]
                    if not hits:
                        key = "ocr" + str(len(anchors))
                        anchors[key] = (x, y, label)
                        hits = [key]
                    if len(hits) == 1:
                        k = hits[0]
                        values[k] = value if k not in values else None
    return values


def evaluate(series):
    finite = {k: v for k, v in series.items() if fx.finite(v)}
    if len(finite) < 4:
        return None
    span = max(finite.values()) - min(finite.values())
    if span < 1e-5:
        return None
    levels = [-36, -24, -18, -12, -6]
    curve = [finite.get(str(n)) for n in levels]
    verified = all(fx.finite(v) for v in curve) and "repeat" in finite
    if verified:
        diff = np.diff(curve)
        verified = bool(
            (np.all(diff > 0) or np.all(diff < 0))
            and abs(curve[2] - finite["repeat"]) <= 0.02 * abs(curve[-1] - curve[0])
        )
    if verified:
        xp, fp = (curve, levels) if diff[0] > 0 else (curve[::-1], levels[::-1])
        verified = "-15" in finite and abs(float(np.interp(finite["-15"], xp, fp)) + 15) <= 1
    return dict(
        samples=finite,
        confidence="validated level response" if verified else "experimental",
        scale=curve if verified else None,
        dbfs=levels if verified else None,
    )


def bar_traces(images):
    """Find long, contiguous runs of pixels changing with calibration level."""
    if not all(tag in images for tag in ("-36", "-6", "repeat")):
        return {}
    low = np.asarray(images["-36"], dtype=np.int16)
    high = np.asarray(images["-6"], dtype=np.int16)
    if low.shape != high.shape:
        return {}
    changed = np.max(abs(low - high), axis=2) > 55
    traces = {}
    for vertical, mask in enumerate((changed, changed.T)):
        last = -10
        for row, line in enumerate(mask):
            if row - last < 6:
                continue
            edges = np.flatnonzero(np.diff(np.r_[False, line, False]))
            for start, end in edges.reshape(-1, 2):
                if end - start < 32:
                    continue
                strip = (low.transpose(1, 0, 2) if vertical else low)[row, start:end]
                trace = dict(
                    vertical=vertical,
                    row=row,
                    start=int(start),
                    end=int(end),
                    size=list(images["-36"].size),
                    background=strip.tolist(),
                )
                series = {tag: trace_value(img, trace) for tag, img in images.items()}
                result = evaluate(series)
                if result and result["scale"]:
                    traces["bar" + str(len(traces))] = trace
                    last = row
                    if len(traces) >= 8:
                        return traces
                    break
    return traces


def trace_value(image, trace):
    if list(image.size) != trace["size"]:
        return None
    pixels = np.asarray(image)
    if trace["vertical"]:
        pixels = pixels.transpose(1, 0, 2)
    strip = pixels[trace["row"], trace["start"] : trace["end"]]
    return float(np.mean(np.max(abs(strip - np.asarray(trace["background"])), axis=1) > 55))


def learn(name, region=None):
    plugin, stamp = bundle(name)
    readings, anchors, metadata, images = {}, {}, {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "signal.wav"
        for tag, l, r in signals():
            write_wave(path, l, r)
            sample = probe(plugin, path)
            readings[tag] = fields(sample, region, anchors)
            if not region and "end" in sample:
                images[tag] = sample["end"]
            if tag == "-18" and "frames" in sample:
                metadata = sample["frames"][-1]
                for k, p in metadata.items():
                    response = [f[k]["value"] for f in sample["frames"]]
                    p["response_500ms"] = response
                    p["settled_by_s"] = next(
                        (
                            0.5 * (i + 1)
                            for i in range(len(response) - 1)
                            if all(abs(v - response[-1]) < 0.001 for v in response[i:])
                        ),
                        None,
                    )
                if "end" in sample:
                    METERS.mkdir(parents=True, exist_ok=True)
                    sample["end"].save(METERS / (slug(name) + ".png"))
    traces = bar_traces(images)
    for tag, img in images.items():
        for key, trace in traces.items():
            readings[tag][key] = trace_value(img, trace)
    outputs = {}
    for key in sorted(set().union(*readings.values())):
        series = {k: v.get(key) for k, v in readings.items()}
        result = evaluate(series)
        if key == "avg" and plugin == "pink":
            fx.check(
                fx.finite(series["pink"])
                and series["pink"] > 90
                and series["pink"] == series["pink2"]
                and fx.finite(series["white"])
                and series["pink"] > series["white"],
                "Pink reference self-test failed.",
            )
            result = dict(samples=series, confidence="reference", unit="/100", scale=None)
        if result:
            if key in metadata:
                result["source"] = "output" if metadata[key]["category"] >> 16 == 2 else "parameter"
            else:
                result["source"] = "DSP" if key == "avg" else "editor"
            outputs[key] = result
    profile = dict(
        name=name,
        stamp=stamp,
        region=region,
        anchors=anchors,
        parameters=metadata,
        outputs=outputs,
        traces=traces,
        bundle_path=plugin,
        method="reference DSP"
        if plugin == "pink"
        else ("Audio Unit + editor" if plugin.endswith(".component") else "VST3 + editor"),
        version=sample.get("version", stamp),
        calibration_seconds=2,
    )
    fx.save(METERS / (slug(name) + ".json"), profile)
    return profile


def load(name):
    path = METERS / (slug(name) + ".json")
    if not path.exists() and slug(name) == slug(PINK):
        learn(PINK)
    fx.check(path.exists(), f"First run Learn meter {name}.")
    profile = json.loads(path.read_text())
    plugin, stamp = bundle(name)
    fx.check(profile["stamp"] == stamp, "Meter changed. Calibrate again.")
    return profile, plugin


def read(profile, plugin, audio, seconds):
    sample = probe(plugin, audio, seconds)
    values = fields(sample, profile["region"], dict(profile["anchors"]))
    if "end" in sample:
        for key, trace in profile.get("traces", {}).items():
            values[key] = trace_value(sample["end"], trace)
    return {k: values.get(k) for k in profile["outputs"]}, sample


def describe(profile):
    lines = [profile["name"] + " / " + profile["method"]]
    if profile.get("bundle_path") and profile["bundle_path"] != "pink":
        lines.append(profile["bundle_path"])
    lines.append("Profile: " + str(METERS / (slug(profile["name"]) + ".json")))
    for key, result in profile["outputs"].items():
        label = profile["parameters"].get(key, {}).get("label", "")
        if key in profile["anchors"]:
            x, y, _ = profile["anchors"][key]
            label = f"editor x={x:.2f} y={y:.2f}"
        lines.append(f"{key} {label} — {result['confidence']}")
    if not profile["outputs"]:
        lines.append(
            "No repeatable output detected. Try selecting a bar or needle in the saved editor image."
        )
    return "\n".join(lines)


def goal(text, rules):
    # Explicit targets override previously taught ranges. A preference alone
    # never starts a render or authorises a processor change.
    parts = text.strip().split("=")
    fx.check(len(parts) <= 2, "Use Meter:output=target.")
    name, _, key = parts[0].strip().partition(":")
    name = name.strip()
    profile, plugin = load(name)
    outputs = profile["outputs"]
    key = key.strip() or (next(iter(outputs)) if len(outputs) == 1 else "")
    fx.check(key in outputs, f"Choose an output for {name} with :output. " + describe(profile))
    field = outputs[key]
    fx.check(field["confidence"] != "experimental", "Experimental output. Read only.")
    number = r"(-?\d+(?:\.\d+)?)"
    if len(parts) == 2:
        match = re.fullmatch(number + r"(?:\s*\.\.\s*" + number + r")?", parts[1].strip().rstrip("%"))
    else:
        pattern = (
            re.escape(name)
            + r"(?::"
            + re.escape(key)
            + r")?\s*(?:=|between\s+|target\s+)"
            + number
            + r"(?:\s*(?:and|\.\.)\s*"
            + number
            + r")?"
        )
        match = next((m for rule in reversed(rules) if (m := re.search(pattern, rule, re.I))), None)
        if not match and plugin == "pink":
            match = next(
                (
                    m
                    for rule in reversed(rules)
                    if (
                        m := re.search(
                            r"between\s+" + number + r"\s+and\s+" + number + r"\s+on\s+YodoPinkMeter",
                            rule,
                            re.I,
                        )
                    )
                ),
                None,
            )
    fx.check(match, "Supply a target or teach one with Remember: Meter:output=low..high")
    low, high = map(float, (match[1], match[2] or match[1]))
    limits = (0, 100) if plugin == "pink" else (-36, -6)
    fx.check(limits[0] <= low <= high <= limits[1], f"Target outside calibrated limits {limits}.")
    return dict(profile=profile, plugin=plugin, key=key, low=low, high=high)


def calibrated(field, value):
    fx.check(fx.finite(value), "Missing or ambiguous reading. Check the meter.")
    if not field["scale"]:
        return value
    scale, levels = field["scale"], field["dbfs"]
    if scale[0] > scale[-1]:
        scale, levels = scale[::-1], levels[::-1]
    fx.check(scale[0] <= value <= scale[-1], "Outside the calibrated meter range.")
    return float(np.interp(value, scale, levels))


async def render(api, call, state, targets, report=False):
    fx.check((await call("get_play_state"))["ret"] == 0, "Stop REAPER first.")
    fx.check(api.same_session(state, await api.snapshot(call)), "Session changed before render.")
    bounds = await api.analysis_range(call, state)
    if bounds:
        start, end = bounds["start_time"], bounds["end_time"]
    else:
        duration = (await call("get_project_length"))["ret"]
        fx.check(fx.finite(duration) and duration >= 1, "Need at least one second of audio.")
        start, end = 0.0, min(30.0, duration)
    with tempfile.TemporaryDirectory() as work:
        path = Path(work) / "master.wav"
        result = await call(
            "render_project",
            output_path=str(path),
            start_time=start,
            end_time=end,
            skip_postprocessing=True,
        )
        fx.check(
            path.is_file() and not result.get("missing_files") and not result.get("silent"),
            "No reliable master render. Check project media and render settings.",
        )
        values = []
        for target in targets:
            profile, plugin = target["profile"], target["plugin"]
            readings, sample = read(profile, plugin, path, end - start)
            if report:
                values.append(readings)
            else:
                key = target["key"]
                value = calibrated(profile["outputs"][key], readings[key])
                if plugin != "pink":
                    repeat, _ = read(profile, plugin, path, end - start)
                    again = calibrated(profile["outputs"][key], repeat[key])
                    fx.check(abs(again - value) <= 0.2, "Meter reading was not repeatable.")
                values.append(value)
        fx.check(
            sample["rms"] > 1e-6 and api.same_session(state, await api.snapshot(call)),
            "Silent render or session changed.",
        )
        return dict(
            seconds=end - start,
            values=values,
            peak=sample["peak"],
            correlation=sample["correlation"],
            crest=20 * math.log10(sample["peak"] / sample["rms"]),
        )


def losses(targets, reading):
    return [max(t["low"] - v, v - t["high"], 0) for t, v in zip(targets, reading["values"])]


def rejection_reason(targets, current, candidate, baseline, minimum_improvement):
    old, new = losses(targets, current), losses(targets, candidate)
    if candidate["peak"] >= 1:
        return "sample peak reached full scale"
    correlation = baseline["correlation"]
    if correlation is not None and (
        candidate["correlation"] is None or candidate["correlation"] < correlation - 0.02
    ):
        return "stereo correlation fell"
    if candidate["crest"] < baseline["crest"] - 0.5:
        return "crest factor fell"
    if any(after > before for after, before in zip(new, old)):
        return "distance to target increased"
    if sum(old) - sum(new) <= minimum_improvement:
        return f"improvement did not exceed the {minimum_improvement:g} cutoff"
    return None


def better(targets, current, candidate, baseline, *, minimum_improvement=0.25):
    return rejection_reason(targets, current, candidate, baseline, minimum_improvement) is None


async def restore(api, call, record, count):
    for _ in range(count):
        step = record["steps"][-1]
        await api.handle(dict(action="apply", plan=step), call, restoring=True)
        record["steps"].pop()
        if record["steps"]:
            fx.save(api.UNDO, record)
        else:
            api.UNDO.unlink()


async def optimize(api, call, state, processor, targets, *, planner=None, prompt="", match=None):
    fx.check(not any(t["soloed"] for t in state["tracks"]), "Clear solos first.")
    plugin = await fx.discover(processor, state["tracks"], state["master"], call)
    fx.check(
        plugin
        and "meter" not in slug(plugin["name"])
        and not any(slug(t["profile"]["name"]) in slug(plugin["name"]) for t in targets),
        "Name a separate processor and specify its track.",
    )
    key = fx.profile(plugin)
    path = PROCESSORS / (key + ".json")
    history = json.loads(path.read_text()) if path.exists() else []
    names = [slug(t["profile"]["name"]) + ":" + t["key"] for t in targets]
    hints = {}
    if any(t["key"] == "avg" and slug(t["profile"]["name"]) == slug(PINK) for t in targets):
        for obs in fx.observations():
            if obs["profile"] != key:
                continue
            before, after = obs["before"].get("pink_estimate"), obs["after"].get("pink_estimate")
            if fx.finite(before) and fx.finite(after):
                hints[obs["parameter"]] = (after - before) * (obs["end"] - obs["start"])
    eligible = match.eligible if match else fx.editable
    controls = [p for p in plugin["params"] if eligible(p)]
    fx.check(controls, "No continuous processor controls.")

    async def observe():
        if match:
            return await match.observe(api, call, state)
        return await render(api, call, state, targets)

    baseline = current = await observe()
    await fx.confirm(call, plugin)
    record = dict(state=state, steps=[])
    prior = json.loads(api.UNDO.read_text()) if api.UNDO.exists() else None
    span = api.range_label(state) or ("Whole track" if match else "First 30 s or shorter")
    lines = [f"{span} / {names}", f"Start {current['values']}"]
    if match:
        lines = [f"{span} / Reference EQ", f"Starting tonal distance {current['values'][0]:.2f} dB RMS"]
    attempted = set()
    origin = [p["normalized"] for p in plugin["params"]]

    async def verify():
        fx.check(api.same_session(state, await api.snapshot(call)), "Mixer changed.")

    def checkpoint(step):
        record["steps"].append(step)
        fx.save(api.UNDO, record)

    trials = []
    stop_reason = "Trial limit reached."
    unsupported = set()
    calibration = []
    gain_origin = {}
    if match:
        from reference_eq import displayed_gain

        gain_origin = {
            p["index"]: displayed_gain(p)
            for p in controls
            if fx.is_michelangelo_band_gain(plugin, p) and displayed_gain(p) is not None
        }
    if match and match.calibrate:
        for p in controls:
            i, position = p["index"], p["normalized"]
            if "gain" not in p["name"].casefold():
                continue
            if i in gain_origin:
                steps = (0.04, -0.04, 0.12, -0.12)
            else:
                directions = [delta for delta in (0.02, -0.02) if 0 <= position + delta <= 1]
                steps = (
                    [max(directions, key=lambda d: match.guide_priority(p, d, plugin["params"]))]
                    if directions
                    else []
                )
            for delta in steps:
                if not 0 <= position + delta <= 1:
                    continue
                if any(
                    item.get("calibration") is True
                    and item["parameter"] == i
                    and abs(item["position"] - position) <= 0.05
                    and (i not in gain_origin or item["delta"] == delta)
                    for item in history
                ):
                    continue
                calibration.append((i, delta))
        lines.append(f"EQ calibration / {len(calibration)} unmeasured gain trials near the starting settings")
    measured_controls = 0
    for calibration_move in [*calibration, *([None] * (10 if match else 6))]:
        if calibration_move is not None:
            i, delta = calibration_move
        else:
            if not any(losses(targets, current)):
                break
            # Prefer historically useful directions, including reverse moves
            # when this session needs the opposite response.
            choices = []
            for p in plugin["params"]:
                i = p["index"]
                if i in unsupported or not eligible(p):
                    continue
                deltas = (0.01, -0.01)
                if match and "gain" in p["name"].casefold():
                    deltas += (0.02, -0.02, 0.03, -0.03)
                if i in gain_origin:
                    deltas += (0.04, -0.04, 0.06, -0.06, 0.12, -0.12)
                for delta in deltas:
                    end = round(p["normalized"] + delta, 6)
                    if (
                        (i, delta) in attempted
                        or not 0 <= end <= 1
                        or abs(end - origin[i]) > (0.18 if i in gain_origin else 0.030001)
                    ):
                        continue
                    # Older octave measurements only break ties. Actual target
                    # measurements always determine whether the move is retained.
                    rank = 0
                    tie = hints.get(i, 0) * delta
                    for item in reversed(history) if not match else ():
                        if item["meters"] == names and item["parameter"] == i:
                            predicted = [
                                v + (b - a) * delta / item["delta"]
                                for v, a, b in zip(
                                    current["values"], item["before"]["values"], item["after"]["values"]
                                )
                            ]
                            rank = sum(losses(targets, current)) - sum(
                                losses(targets, dict(values=predicted))
                            )
                            break
                    if match:
                        rank = match.rank(current, history, i, delta, p["normalized"])
                        # A gain move can shape a flat band where frequency and Q alone cannot.
                        tie = 10 * int("gain" in p["name"].casefold()) + match.guide_priority(
                            p, delta, plugin["params"]
                        )
                    choices.append((rank, tie, i, delta))
            if not choices:
                stop_reason = "No eligible moves remain."
                break
            if planner is None:
                _, _, i, delta = max(choices, key=lambda c: c[:2])
            else:
                allowed = {(i, delta) for _, _, i, delta in choices}
                payload = dict(
                    processor=plugin["name"],
                    controls=[p for p in plugin["params"] if fx.editable(p)],
                    current=current,
                    baseline=baseline,
                    targets=[
                        dict(output=name, low=t["low"], high=t["high"]) for name, t in zip(names, targets)
                    ],
                    allowed_moves=[dict(parameter=i, delta=d) for i, d in sorted(allowed)],
                    trials=trials,
                    time_selection=state.get("analysis_range"),
                )
                try:
                    decision = planner(prompt, [], meter_trial=payload)
                    i, delta = decision["parameter"], decision["delta"]
                    if i == -1 and delta == 0:
                        stop_reason = "Codex stopped: " + str(decision["summary"])[:240]
                        break
                    fx.check(
                        type(i) is int and fx.finite(delta) and (i, delta) in allowed,
                        "Codex proposed a move outside the allowed list.",
                    )
                except (ValueError, RuntimeError, OSError, subprocess.SubprocessError, KeyError) as exc:
                    stop_reason = f"Planning stopped: {exc}"
                    break
            attempted.add((i, delta))
        raw = await call(
            "track_fx_get_param",
            track_index=plugin["track_index"],
            fx_index=plugin["fx_index"],
            param_index=i,
        )
        if raw["min"] != 0 or raw["max"] != 1:
            unsupported.add(i)
            continue
        plan = dict(state=state, fx=plugin, parameter=i, delta=delta, reference_gain=i in gain_origin)
        updated = await fx.apply(plan, call, None, verify, "", checkpoint, trial=True)
        keep = False
        try:
            gain = displayed_gain(updated["params"][i]) if i in gain_origin else None
            if i in gain_origin and (gain is None or abs(gain - gain_origin[i]) > 4.0):
                lines.append(
                    f"{plugin['params'][i]['name']} {delta:+.0%} / reverted (displayed gain outside the 4 dB bound)"
                )
                continue
            candidate = await observe()
            await fx.confirm(call, updated)
            reason = rejection_reason(targets, current, candidate, baseline, 0.05 if match else 0.25)
            accepted = reason is None and calibration_move is None
            control = plugin["params"][i]["name"]
            history.append(
                dict(
                    processor=plugin["name"],
                    control=control,
                    meters=names,
                    parameter=i,
                    delta=delta,
                    before=current,
                    after=candidate,
                    accepted=accepted,
                )
            )
            if match:
                history[-1].update(
                    position=plugin["params"][i]["normalized"],
                    calibration=calibration_move is not None,
                    displayed_before=plugin["params"][i].get("display"),
                    displayed_after=updated["params"][i].get("display"),
                    shape_delta={b: candidate["shape"][b] - value for b, value in current["shape"].items()},
                )
            trials.append(history[-1])
            fx.save(path, history)
            if calibration_move is not None:
                measured_controls += 1
                lines.append(f"Measured {control} {delta:+.0%} and restored its starting setting.")
            elif match:
                change = current["values"][0] - candidate["values"][0]
                outcome = "kept" if accepted else f"reverted ({reason})"
                lines.append(
                    f"{control} {delta:+.0%} / {candidate['values'][0]:.3f} dB RMS "
                    f"({change:+.3f} dB improvement) / {outcome}"
                )
            else:
                lines.append(
                    f"{control} {delta:+.0%} {candidate['values']} " + ("kept" if accepted else "reverted")
                )
            if accepted:
                current, plugin, keep = candidate, updated, True
                attempted.discard((i, delta))
                attempted.add((i, -delta))
        finally:
            if not keep:
                await restore(api, call, record, 1)
                if not record["steps"] and prior:
                    fx.save(api.UNDO, prior)
    if match:
        if measured_controls:
            lines.append(f"Saved {measured_controls} measured control responses in {path}")
        lines.append(f"Final tonal distance {current['values'][0]:.2f} dB RMS")
        lines.append(match.level_report(current["lufs"]))
    else:
        lines.append(f"Final {current['values']}")
    lines.append(
        "Target reached." if not any(losses(targets, current)) else "Target still unmet. " + stop_reason
    )
    if record["steps"]:
        for p, start in zip(plugin["params"], origin):
            if abs(p["normalized"] - start) > 1e-5:
                lines.append(
                    f"{p['name']} {start:.2%} → {p['normalized']:.2%} of travel ({p.get('display', '')})"
                )
        lines.append("Roll back restores this entire run.")
    try:
        with (ROOT / "Lessons.txt").open("a", encoding="utf-8") as log:
            log.write("\n".join(lines) + "\n\n")
    except OSError as exc:
        lines.append(f"Could not append lesson: {exc}")
    return dict(status="APPLIED" if record["steps"] else "NO CHANGES", text="\n".join(lines))


def master_question(prompt):
    """Recognize direct read requests before the generic chat/inspection planner."""
    text = " ".join(fx.words(prompt))
    if not re.search(r"meter\b", text) or not re.search(r"\b(master|airwindows|yodopinkmeter)\b", text):
        return False
    if not re.search(
        r"\b(read|check|show|score|reading|value|readout|display|showing|say|average|avg)\b", text
    ):
        return False
    return bool(
        re.fullmatch(
            r"(?:(?:ok|okay|please|can you|could you|would you) )*"
            r"(?:read|check|show|tell me|give me|measure|what is|what s|what does) .+",
            text,
        )
        and not re.search(r"\b(mean|means|work|explain|how|why|change|set|optimize|improve|adjust)\b", text)
    )


def meter_title(entry):
    title = re.sub(r"^(?:vst3?|au|js|clap)\s*:\s*", "", entry["name"], flags=re.I).split(" (")[0].strip()
    if (
        "".join(fx.words(title)) in ("meter", "airwindowsmeter", "meterairwindows")
        and "airwindows" in entry["name"].lower()
    ):
        return "Airwindows Meter"
    return title


def remember_reading(state, name, readings, source, units):
    fx.save(
        ROOT / "Skills" / "Last meter reading.json",
        dict(
            name=name,
            project=state["project"],
            master_guid=state["master"].get("guid"),
            analysis_range=state.get("analysis_range"),
            source=source,
            readings=readings,
            units=units,
        ),
    )


async def master_read(api, call, prompt, teach=None):
    chain = (await call("track_fx_get_list", track_index=-1))["fx"]
    active = [f for f in chain if f["enabled"] and not f["offline"]]
    path = ROOT / "Skills" / "Master meter.json"
    saved = json.loads(path.read_text()) if path.exists() else {}
    slot = re.search(r"\bfx\s*#?\s*(\d+)\b", prompt, re.I)
    words = "".join(fx.words(prompt))
    named = []
    for item in active:
        token = "".join(fx.words(meter_title(item)))
        if len(token) > 4 and token != "meter" and token in words:
            named.append(item)
    if slot:
        matches = [f for f in active if f["index"] + 1 == int(slot[1])]
    elif named:
        matches = named
    elif "airwindows" in words or "yodopink" in words:
        brand = "airwindows" if "airwindows" in words else "yodopink"
        matches = [
            f for f in active if brand in "".join(fx.words(f["name"])) and "meter" in f["name"].lower()
        ]
    else:
        matches = [f for f in active if f["name"] == saved.get("name")]
        if not matches:
            matches = [
                f
                for f in active
                if "meter" in meter_title(f).lower()
                or (METERS / ("".join(fx.words(meter_title(f)))[:100] + ".json")).is_file()
            ]
    if len(matches) != 1:
        choices = ", ".join(f"FX {f['index'] + 1} {f['name']}" for f in matches or active)
        return dict(
            status="METER",
            text="Choose one enabled master meter by name or number. "
            "For example, Read master meter FX 2.\n" + (choices or "No active master FX."),
        )
    entry = matches[0]
    index = entry["index"]
    title = meter_title(entry)
    heading = f"Master FX {index + 1} / {entry['name']}"
    binding = saved if saved.get("name") == entry["name"] else {}
    if teach:
        binding = dict(name=entry["name"])
        if teach[4]:
            binding["bundle"] = teach[4].strip()
        if teach[2]:
            binding[teach[2].lower()] = teach[3]
    title = binding.get("bundle", title)
    selection = await api.time_selection(call)
    # A live display can include audio outside a selection.
    if selection and "parameter" in binding:
        return dict(
            status="METER",
            text=heading
            + "\nA live parameter cannot isolate a time selection. Use Read meter "
            + title
            + " for a rendered measurement.",
        )
    if not selection and "output" not in binding and "bundle" not in binding:
        # REAPER exposes formatted parameter values, but does not indicate
        # which are readouts. Only trust explicit score labels or taught IDs.
        page = await call("get_fx_params", track_index=-1, fx_index=index, offset=0, limit=100)
        fx.check(page["fx_name"] == entry["name"], "Master FX changed. Retry.")
        params = list(page["params"])
        while page.get("truncated") and len(params) < 1000:
            page = await call("get_fx_params", track_index=-1, fx_index=index, offset=len(params), limit=100)
            fx.check(page["fx_name"] == entry["name"] and page["params"], "Master FX changed. Retry.")
            params.extend(page["params"])
        if "parameter" in binding:
            matches = [p for p in params if str(p["index"] + 1) == binding["parameter"]]
            fx.check(
                len(matches) == 1 and matches[0]["name"] == binding.get("label", matches[0]["name"]),
                "Meter parameter missing or renamed. Teach the output again.",
            )
        else:
            matches = [
                p
                for p in params
                if re.fullmatch(
                    r"(?:(?:avg|average|live|meter|match|tonal match|pink) )*score", p["name"].strip(), re.I
                )
            ]
        if len(matches) == 1:
            p = matches[0]
            text = p.get("display", "").strip()
            if re.fullmatch(r"[-+]?\d+(?:[.,]\d+)?\s*(?:%|/100|dB(?:FS)?|LUFS)?", text, re.I):
                if teach:
                    fx.save(path, dict(name=entry["name"], parameter=str(p["index"] + 1), label=p["name"]))
                remember_reading(await api.snapshot(call), title, {p["name"]: text}, "live", {})
                return dict(
                    status="METER",
                    text=f"{heading}\n{p['name']}  {text}\nCurrent REAPER parameter display. It may hold the last value when stopped.",
                )
        fx.check(
            "parameter" not in binding,
            "The taught parameter has no numeric display. Check playback and the parameter number.",
        )
    if (await call("get_play_state"))["ret"] != 0:
        return dict(
            status="METER",
            text=heading + "\nStop playback and ask again to measure a temporary master render.",
        )
    state = await api.snapshot(call)
    state["analysis_range"] = selection
    fx.check(state["master"]["fx_names"] == [f["name"] for f in chain], "Master FX changed. Retry.")
    profile_path = METERS / (slug(title) + ".json")
    if not profile_path.exists() and slug(title) != slug(PINK):
        fx.check(
            "bundle" in binding or "meter" in title.lower(),
            f"{heading} has no known meter profile. Specify the trusted bundle with Teach master meter FX {index + 1} as <bundle name>.",
        )
        try:
            learn(title)
        except ValueError as exc:
            return dict(
                status="METER",
                text=f"{heading}\n{exc}\nIf the filename differs, use Teach master meter FX {index + 1} as <bundle name>.",
            )
    profile, plugin = load(title)
    outputs = profile["outputs"]
    if not outputs:
        return dict(
            status="METER",
            text=heading + "\n" + describe(profile) + f"\nSee {profile_path.with_suffix('.png')}",
        )
    key = binding.get("output")
    if key and key not in outputs:
        raise ValueError("Unknown meter output. " + describe(profile))
    result = await render(api, call, state, [dict(profile=profile, plugin=plugin)], report=True)
    values = result["values"][0]
    keys = [key] if key else list(outputs)
    lines = [heading]
    for k in keys:
        v = values.get(k)
        if not fx.finite(v):
            continue
        if plugin == "pink":
            lines.append(f"AVG tonal match  {v:.2f}/100")
        else:
            meta = profile["parameters"].get(k, {})
            lines.append(f"{k} {meta.get('label', '')}  {v:.4g}  ({outputs[k]['confidence']})")
    fx.check(len(lines) > 1, "No usable reading for this audio. Check the meter calibration and signal.")
    if teach:
        fx.save(path, binding)
    if len(keys) > 1:
        lines.append(f"To select one output, use Teach master meter FX {index + 1} output {keys[0]}.")
    remember_reading(
        state,
        PINK if plugin == "pink" else title,
        {k: values.get(k) for k in keys},
        "render",
        {k: outputs[k].get("unit", "raw") for k in keys},
    )
    method = (
        "YodoPinkMeter reference DSP"
        if plugin == "pink"
        else f"Fresh meter instance at default settings ({Path(plugin).name})"
    )
    lines.append(f"Profile: {profile_path}")
    span = api.range_label(state) or f"first {result['seconds']:g} s"
    lines.append(f"{method} on the final master render, {span}. The live display can differ.")
    return dict(status="METER", text="\n".join(lines))


async def score_request(api, call, prompt, action, planner=None):
    target = re.search(
        r"\b(?:lower than|below|at least|reach(?:es)?|target(?: of)?|to)\s*(\d+(?:\.\d+)?)\s*%",
        prompt,
        re.I,
    )
    if not (
        target
        and re.search(r"\b(?:improve|raise|increase|optimize|optimise)\b", prompt, re.I)
        and re.search(r"\bscore\b", prompt, re.I)
        and re.search(r"\bMichelangelo\b", prompt, re.I)
    ):
        return None
    fx.check(action == "ask", "Press Enter to run meter-guided optimization.")
    state = await api.snapshot(call)
    path = ROOT / "Skills" / "Last meter reading.json"
    previous = json.loads(path.read_text()) if path.exists() else {}
    explicit_pink = bool(re.search(r"\bYodoPinkMeter\b", prompt, re.I))
    master_meters = [name for name in state["master"]["fx_names"] if "meter" in name.lower()]
    if re.search(r"\bAirwindows\b", prompt, re.I) or (
        not explicit_pink and previous and previous.get("name") != PINK
    ):
        raise ValueError(
            "This meter has no validated percentage objective. Specify a calibrated output and its units, or explicitly target YodoPinkMeter AVG."
        )
    fx.check(
        explicit_pink
        or previous.get("name") == PINK
        or (not previous and len(master_meters) == 1 and "yodopinkmeter" in master_meters[0].lower()),
        "Which meter reported that percentage? Name the meter and output before optimizing.",
    )
    if not explicit_pink and previous.get("source"):
        fx.check(
            previous["project"] == state["project"]
            and previous.get("master_guid") == state["master"].get("guid"),
            "The last meter reading belongs to a different project. Read the meter again.",
        )
        bounds = await api.analysis_range(call, state)
        fx.check(
            previous["source"] == "render"
            and previous.get("analysis_range") == bounds
            and fx.finite(previous["readings"].get("avg")),
            "Read YodoPinkMeter AVG again for the current time selection, or name it explicitly.",
        )
    processor = "Michelangelo"
    track = re.search(r"\btrack\s*#?\s*(\d+)\b", prompt, re.I)
    if track:
        processor += " on track " + track[1]
    elif re.search(r"\bmaster\b", prompt, re.I):
        processor += " on master"
    objective = goal(f"{PINK}:avg={target[1]}..100", api.preferences())
    return await optimize(api, call, state, processor, [objective], planner=planner, prompt=prompt)


async def command(api, call, prompt, action, *, planner=None):
    teach = re.fullmatch(
        r"teach master meter fx (\d+)(?: (parameter|output) (\w+))?(?: as (.+))?", prompt, re.I
    )
    if teach:
        fx.check(action == "ask", "Press Enter to teach the meter.")
        fx.check(
            not (teach[4] and teach[2] and teach[2].lower() == "parameter"),
            "Use parameter for REAPER or output for a meter bundle.",
        )
        return await master_read(api, call, prompt, teach)
    score = await score_request(api, call, prompt, action, planner)
    if score is not None:
        return score
    if master_question(prompt) and not re.match(r"read meter (?!.*\bmaster\b)", prompt, re.I):
        return await master_read(api, call, prompt)
    learn_cmd = re.fullmatch(
        r"learn meter (.+?)(?: on (?:(?:the|my) )?master(?: track)?)?[.!]?", prompt, re.I
    )
    if not learn_cmd:
        learn_cmd = re.fullmatch(
            r"learn (?:the )?(.+?meter) on (?:(?:the|my) )?master(?: track)?[.!]?", prompt, re.I
        )
    read_cmd = re.fullmatch(r"read meter (.+)", prompt, re.I)
    run = re.fullmatch(r"optimi[sz]e (.+?) using (.+)", prompt, re.I)
    if not run:
        natural = re.fullmatch(
            r"use (.+?) to .+?until YodoPinkMeter reaches (?:an average of )?(\d+(?:\.\d+)?)%?[.!]?",
            prompt,
            re.I,
        )
        if natural:
            run = (None, natural[1], "YodoPinkMeter=" + natural[2])
    if not (learn_cmd or read_cmd or run):
        return None
    fx.check(action == "ask", "Press Enter to run meter commands.")
    if learn_cmd:
        name = learn_cmd[1]
        region = None
        match = re.fullmatch(r"(.+?) (bar|needle) ([.\d ]+)", name, re.I)
        if match:
            name = match[1]
            x, y, w, h = map(float, match[3].split())
            fx.check(
                min(x, y) >= 0 and min(w, h) > 0 and x + w <= 1 and y + h <= 1, "Use fractions of the editor."
            )
            region = [match[2].lower(), x, y, w, h]
        profile = learn(name.strip(), region)
        return dict(status="METER" if profile["outputs"] else "NO OUTPUT", text=describe(profile))
    state = await api.snapshot(call)
    if read_cmd:
        if not (METERS / (slug(read_cmd[1]) + ".json")).exists() and slug(read_cmd[1]) != slug(PINK):
            learn(read_cmd[1])
        profile, plugin = load(read_cmd[1])
        result = await render(api, call, state, [dict(profile=profile, plugin=plugin)], report=True)
        if any(fx.finite(value) for value in result["values"][0].values()):
            remember_reading(
                state,
                PINK if plugin == "pink" else profile["name"],
                result["values"][0],
                "render",
                {k: v.get("unit", "raw") for k, v in profile["outputs"].items()},
            )
        return dict(
            status="METER",
            text=describe(profile)
            + "\nRaw readings / "
            + (api.range_label(state) or "first 30 s or shorter")
            + "\n"
            + json.dumps(result["values"][0], indent=2),
        )
    names = run[2].split(",")
    fx.check(1 <= len(names) <= 3, "Use up to three meter targets.")
    targets = [goal(t, api.preferences()) for t in names]
    return await optimize(api, call, state, run[1], targets, planner=planner, prompt=prompt)
