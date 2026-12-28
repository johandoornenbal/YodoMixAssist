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
    def __init__(self, number, reference, reference_lufs=None):
        self.number = number
        self.reference = reference
        self.reference_lufs = reference_lufs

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

    def rank(self, current, history, parameter, delta, position):
        samples = [item for item in history if item["parameter"] == parameter and item.get("shape_delta")]
        if not samples:
            return 0
        sample = min(
            reversed(samples[-100:]),
            key=lambda item: (abs(item["position"] - position), item["delta"] != delta),
        )
        if abs(sample["position"] - position) > 0.10:
            return 0
        predicted = {
            b: current["shape"][b] + sample["shape_delta"][b] * delta / sample["delta"] for b in BANDS
        }
        return current["values"][0] - self.distance(predicted)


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
    return await meters.optimize(
        api,
        call,
        state,
        f"{processor} on track {number}",
        [dict(profile={"name": "Reference EQ"}, key="distance_db", low=0, high=1)],
        match=Match(number, reference["shape"], reference.get("integrated_lufs")),
    )
