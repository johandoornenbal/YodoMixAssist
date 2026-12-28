"""Saved post-FX track spectra and local reference EQ matching."""

import json
import math
import re
import statistics

import fx_learning as fx
import meters

REFERENCES = meters.ROOT / "References"
BANDS = ("125", "250", "500", "1000", "2000", "4000", "8000")
PROFILE_VERSION = 1


def profile_path(name):
    fx.check(
        re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9 _-]{0,63}", name),
        "Use a reference name of up to 64 letters, digits, spaces, underscores or hyphens.",
    )
    return REFERENCES / (name.casefold() + ".json")


def track(state, number):
    fx.check(type(number) is int and 1 <= number <= len(state["tracks"]), "Choose an existing track number.")
    row = state["tracks"][number - 1]
    fx.check(
        not row["muted"] and not row["is_folder"],
        "Choose an unmuted audio track outside the folder bus itself.",
    )
    return row


async def measure_track(api, call, state, number):
    row = track(state, number)
    fx.check(not any(t["soloed"] for t in state["tracks"]), "Clear solos first.")
    fx.check((await call("get_play_state"))["ret"] == 0, "Stop REAPER before measuring.")
    bounds = await api.analysis_range(call, state)
    result = await call("measure_tracks", track_indices=[row["index"]], spectrum=True, **bounds)
    rows = result["tracks"]
    fx.check(
        not result.get("missing_files") and len(rows) == 1 and rows[0]["track_index"] == row["index"],
        "Could not measure the requested track. Check its media.",
    )
    fx.check(api.same_session(state, await api.snapshot(call)), "Session changed during measurement.")
    row = rows[0]
    bands = fx.bands(row)
    fx.check(
        not row.get("silent") and all(b in bands and bands[b] > -95 for b in BANDS),
        "Choose an audible passage with usable vocal-band spectrum.",
    )
    level = statistics.mean(bands[b] for b in BANDS)
    return row, {b: bands[b] - level for b in BANDS}


class Match:
    def __init__(self, number, reference, reference_lufs=None, *, calibrate=False):
        self.number = number
        self.reference = reference
        self.reference_lufs = reference_lufs
        self.calibrate = calibrate
        self.guide = None
        self.guide_correction = {}

    def distance(self, shape):
        return math.sqrt(statistics.mean((shape[b] - self.reference[b]) ** 2 for b in BANDS))

    async def observe(self, api, call, state):
        row, shape = await measure_track(api, call, state, self.number)
        peak, rms = row.get("sample_peak_dbfs"), row.get("rms_dbfs")
        fx.check(
            fx.finite(peak) and fx.finite(rms), "Track peak and RMS are required to check each adjustment."
        )
        return dict(
            values=[self.distance(shape)],
            shape=shape,
            lufs=row.get("integrated_lufs"),
            peak=10 ** (peak / 20),
            crest=peak - rms,
            correlation=row.get("correlation"),
        )

    @staticmethod
    def eligible(parameter):
        name = parameter["name"].casefold()
        return (
            fx.editable(parameter)
            and bool(re.search(r"gain|freq|shelf|bell|\bq\b", name))
            and not re.search(r"input|output|trim|drive|saturat|mix|wet|makeup|make.up", name)
        )

    def level_report(self, target):
        if not (fx.finite(self.reference_lufs) and fx.finite(target)):
            return "Tone comparison removes overall level. Recapture the reference if you need a LUFS comparison."
        difference = self.reference_lufs - target
        return (
            f"Reference {self.reference_lufs:.2f} LUFS / target {target:.2f} LUFS. "
            f"Gain difference for a level-matched listen {difference:+.2f} dB."
        )

    def guide_priority(self, parameter, delta, params):
        if self.guide is None or "gain" not in parameter["name"].lower():
            return 0
        # Use a paired frequency readout when the target EQ labels its bands.
        prefix = parameter["name"].lower().split("gain", 1)[0].strip(" -_")
        if not prefix:
            return 0
        frequency = next(
            (
                display_number(p.get("display", ""))
                for p in params
                if p["name"].lower().startswith(prefix + " ") and "freq" in p["name"].lower()
            ),
            None,
        )
        if not frequency or frequency <= 0:
            return 0
        band = min(BANDS, key=lambda b: abs(math.log(frequency / float(b))))
        return math.copysign(1, delta) * self.guide_correction[band]

    def rank(self, current, history, parameter, delta, position):
        samples = [item for item in history if item["parameter"] == parameter and item.get("shape_delta")]
        if not samples:
            return 0
        sample = min(
            reversed(samples[-100:]),
            key=lambda item: (abs(item["position"] - position), abs(item["delta"] - delta)),
        )
        if abs(sample["position"] - position) > 0.10:
            return 0
        predicted = {
            b: current["shape"][b] + sample["shape_delta"][b] * delta / sample["delta"] for b in BANDS
        }
        improvement = current["values"][0] - self.distance(predicted)
        if self.guide is not None and improvement > 0:
            previous = sum((current["shape"][b] - self.guide[b]) ** 2 for b in BANDS)
            remaining = sum((predicted[b] - self.guide[b]) ** 2 for b in BANDS)
            improvement += 0.25 * (math.sqrt(previous / len(BANDS)) - math.sqrt(remaining / len(BANDS)))
        return improvement


def displayed_gain(parameter):
    text = parameter.get("display", "")
    if not re.fullmatch(r"\s*[-+]?\d+(?:\.\d+)?\s*(?:dB)?\s*", text, re.I):
        return None
    return display_number(text)


def display_number(text):
    match = re.fullmatch(r"\s*([-+]?\d+(?:\.\d+)?)\s*(kHz|Hz|dB)?\s*", text, re.I)
    if not match:
        return None
    return float(match[1]) * (1000 if (match[2] or "").lower() == "khz" else 1)


async def reaeq_probe(api, call, state, match, *, keep=False):
    """Measure one broad correction with a factory ReaEQ, then restore the chain."""
    baseline = await match.observe(api, call, state)
    if baseline["values"][0] <= 1:
        return None, "ReaEQ guide skipped. The starting tone is already within target."

    index = match.number - 1
    original = state["tracks"][index]["fx_names"]
    location = dict(track_index=index)
    slot = len(original)
    expected = None
    retained = False
    try:
        try:
            added = await call("track_fx_add_by_name", **location, fx_name="ReaEQ", position=slot)
        except ValueError as exc:
            fx.check(
                api.same_session(state, await api.snapshot(call)),
                "ReaEQ insertion could not be verified. Inspect the FX chain before retrying.",
            )
            return None, f"ReaEQ guide unavailable. {exc}"
        trial_state = await api.snapshot(call)
        names = trial_state["tracks"][index]["fx_names"]
        fx.check(
            added["fx_index"] == slot
            and names[:slot] == original
            and len(names) == slot + 1
            and re.search(r"\bReaEQ\b", names[slot], re.I),
            "Temporary ReaEQ could not be identified. Inspect the target FX chain.",
        )
        expected = trial_state
        trial_state["analysis_range"] = state["analysis_range"]
        temporary = await fx.inspect(call, index, slot, names[slot])
        changes = []
        frequency = None
        for parameter in temporary["params"]:
            label = parameter["name"].lower()
            if "freq" in label:
                frequency = display_number(parameter.get("display", ""))
            elif "gain" in label and frequency and fx.editable(parameter):
                band = min(BANDS, key=lambda b: abs(math.log(frequency / float(b))))
                correction = round(max(-3, min(3, match.reference[band] - baseline["shape"][band])), 1)
                if abs(correction) >= 0.5:
                    changes.append((parameter["index"], correction))
                frequency = None
        if not changes:
            return None, "ReaEQ guide skipped. No usable band controls were found."
        for parameter, gain in changes:
            fx.check(
                api.same_session(expected, await api.snapshot(call))
                and (await call("get_play_state"))["ret"] == 0,
                "REAPER changed during the ReaEQ guide.",
            )
            applied = await call(
                "set_fx_param", **location, fx_index=slot, param=parameter, value=f"{gain:.1f} dB"
            )
            actual = display_number(applied.get("display", ""))
            fx.check(
                fx.finite(actual) and abs(actual - gain) <= 0.15, "Could not verify temporary ReaEQ gain."
            )
        candidate = await match.observe(api, call, trial_state)
        objective = [dict(low=0, high=1)]
        if not meters.better(objective, baseline, candidate, baseline, minimum_improvement=0.05):
            return None, "ReaEQ trial did not produce a safe tonal improvement."
        if keep:
            fx.check((await call("get_play_state"))["ret"] == 0, "Stop REAPER first.")
            plugin = await fx.inspect(call, index, slot, names[slot])
            fx.check(
                api.same_session(expected, await api.snapshot(call)),
                "FX chain changed during ReaEQ matching.",
            )
            fx.save(api.UNDO, dict(state=trial_state, original_state=state, inserted_eq=plugin))
            retained = True
        curve = {b: candidate["shape"][b] - baseline["shape"][b] for b in BANDS}
        return dict(
            project=state["project"],
            track_guid=state["tracks"][index]["guid"],
            time_selection=state["analysis_range"],
            correction_db=curve,
        ), (
            f"{'ReaEQ kept' if retained else 'Temporary ReaEQ guide'} "
            f"{baseline['values'][0]:.2f} to {candidate['values'][0]:.2f} dB RMS."
        )
    finally:
        if expected is not None and not retained:
            fx.check(
                api.same_session(expected, await api.snapshot(call)),
                "FX chain changed during the ReaEQ guide. Inspect the temporary ReaEQ before retrying.",
            )
            await call("track_fx_delete", **location, fx_index=slot)
            fx.check(
                api.same_session(state, await api.snapshot(call)),
                "Temporary ReaEQ cleanup could not be verified. Inspect the target FX chain.",
            )


async def handle(api, request, call):
    action = request["action"]
    if action == "list_references":
        names = sorted(p.stem for p in REFERENCES.glob("*.json"))
        return dict(status="REFERENCES", text="\n".join(names) or "No saved references.", references=names)
    name = request["reference"].strip()
    path = profile_path(name)
    state = await api.snapshot(call)
    number = request["track"]
    source = track(state, number)
    if action == "capture_reference":
        fx.check(not path.exists(), "A reference with this name already exists. Use a new name.")
        measurement, shape = await measure_track(api, call, state, number)
        fx.save(
            path,
            dict(
                version=PROFILE_VERSION,
                name=name,
                project=state["project"],
                track=source["name"],
                track_guid=source["guid"],
                time_selection=state["analysis_range"],
                shape=shape,
                integrated_lufs=measurement.get("integrated_lufs"),
            ),
        )
        return dict(
            status="SAVED",
            text=f"Saved {name} from {source['name']} in {state['project']}.\n{api.range_label(state)}",
        )
    fx.check(path.is_file(), "Save or select a reference first.")
    reference = json.loads(path.read_text())
    fx.check(
        reference.get("version") == PROFILE_VERSION
        and all(fx.finite(reference.get("shape", {}).get(b)) for b in BANDS),
        "Reference profile is incompatible.",
    )
    processor = request["processor"].strip()
    fx.check(
        processor and not re.search(r"\b(?:master|track\s*#?\s*\d+)\b", processor, re.I),
        "Enter the EQ name. The target track is selected separately.",
    )
    match = Match(
        number,
        reference["shape"],
        reference.get("integrated_lufs"),
        calibrate=request.get("calibrate_eq", True),
    )
    if processor.casefold() == "reaeq":
        guide, report = await reaeq_probe(api, call, state, match, keep=True)
        if guide:
            reference["last_reaeq_guide"] = guide
            fx.save(path, reference)
            report += "\nRoll back removes the ReaEQ instance added by this run."
        return dict(status="APPLIED" if guide else "NO CHANGES", text=report)
    guide_report = ""
    if request.get("reaeq_guide"):
        fx.check(
            await fx.discover(f"{processor} on track {number}", state["tracks"], state["master"], call),
            "Insert the target EQ on the track first.",
        )
        guide, guide_report = await reaeq_probe(api, call, state, match)
        if guide:
            reference["last_reaeq_guide"] = guide
            fx.save(path, reference)
            _, shape = await measure_track(api, call, state, number)
            match.guide_correction = guide["correction_db"]
            match.guide = {band: shape[band] + guide["correction_db"][band] for band in BANDS}
    result = await meters.optimize(
        api,
        call,
        state,
        f"{processor} on track {number}",
        [dict(profile={"name": "Reference EQ"}, key="distance_db", low=0, high=1)],
        match=match,
    )
    if guide_report:
        result["text"] = guide_report + "\n" + result["text"]
    return result
