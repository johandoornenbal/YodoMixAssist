# YodoMixAssist 0.3

YodoMixAssist is a native JUCE macOS app that reads and adjusts your open REAPER project. It includes local reference EQ matching and a Codex-powered assistant for general mix requests.

## Install the standalone app

You need Apple Silicon macOS, REAPER, Xcode Command Line Tools, CMake, uv and the Codex CLI. Install the command-line tools if needed with `xcode-select --install`. Install CMake and uv with `brew install cmake uv`, and install Codex with `brew install --cask codex` if you do not already have it. Run `codex login` for the Assistant tab.

On a first install, clone the repository and enter it:

```bash
git clone https://github.com/johandoornenbal/YodoMixAssist.git
cd YodoMixAssist
```

For an existing checkout, run `git pull --ff-only`. Open REAPER once to create its configuration folders, then quit it. Close any running YodoMixAssist window and run:

```bash
bash scripts/install-standalone-mac.sh
```

The installer builds MeterProbe, installs the companion and REAPER bridge, and creates `~/Applications/YodoMixAssist.app`. Open REAPER with your project, then double-click the app in your home Applications folder. Use **Scan REAPER** to check the connection.

If an earlier install exits with a Qt import error mentioning `_os_sync_wait_on_address`, pull the latest changes and run `bash scripts/install-standalone-mac.sh` with REAPER closed. The standalone installer replaces the older Qt app with the native JUCE build.

**You can remove the YodoMixAssist VST from your projects.** The app connects through the REAPER bridge, which starts with REAPER. Leave Michelangelo or the EQ you want to control installed and inserted on the target track. The older VST interface is still available for existing installations. The standalone installer builds the native app and offline meter host.

In **Assistant**, write multiline instructions and click **Run assistant** or press **Command–Return**. Drag the divider to give the instructions or session report more room.

## Match a vocal reference

1. Open the project with the reference vocal, stop playback, clear solos and choose a representative time selection. In **Reference EQ**, enter a reference name and the source track number shown by **Scan REAPER**. Click **Capture reference**.
2. Select the target passage. You can open a different project after capture and use the same reference. Select the saved reference, enter the target track number and the name of its inserted EQ, then click **Match reference**. If the track has two instances, add the slot to the plugin name, such as **Michelangelo FX 2**.
3. Listen to the result. The report shows the measured tonal distance before and after the trials. The retained settings are visible in REAPER. **Roll back last edit** restores the whole run if the project and controls still match.

The companion measures each track after its FX and fader, and compares level-normalized octave balance from 125 Hz to 8 kHz. The report shows the measured LUFS and gain difference for a level-matched listen when both passages have LUFS readings. The EQ match leaves the track faders alone. Time selections control the passage measured. EQ changes apply to the entire track. Use comparable, audible passages and disable automation writes while the assistant runs.

Saved profiles contain the measured spectrum and source project, track and time range. They live under `~/Documents/REAPER Media/YodoMixAssist/References/`. You can capture a profile from another project by opening it in REAPER first. Reference capture and matching run locally without Codex calls.

To keep the measured ReaEQ correction itself, enter **ReaEQ** as the EQ plugin and click **Match reference**. If the confirmed correction improves the match and passes the audio checks, the assistant keeps its inserted ReaEQ instance. **Roll back last edit** removes that instance.

Before tuning the selected EQ, **Match reference** measures a broad correction with a temporary factory ReaEQ instance. It removes that instance before making any trial edits to the selected EQ. If ReaEQ improves the tonal match and passes the audio checks, the measured curve is saved with the reference and guides the selected EQ's trials. Keep the project and FX chain steady while this runs.

Before matching, the assistant measures each eligible band gain control that has no saved calibration near its current setting. For Michelangelo band gains with a numeric readout, it measures several settings. For other gains it tests a 2% move. It measures the per-band response and restores the control. These measurements are saved locally and guide the first match trial.

Matching tries up to ten moves on eligible continuous EQ controls. Band gain trials can use steps of 1%, 2% or 3% of the control range, with a 3% limit from the starting setting for ordinary controls. Michelangelo band gain trials can move farther while staying within 4 dB of the starting displayed gain for retained changes. The app records the measured response of each trial, including rejected trials, under `Skills/Processors/` in the same folder. It uses those per-band responses at nearby settings to rank moves on later tasks with that EQ. When you switch EQs, the saved reference carries over and the assistant starts collecting responses for the new plugin. These are measurements from real sessions, so the assistant rechecks every move against the current audio. Matching aims for broad tonal similarity and reports the result when it reaches the distance threshold or runs out of trials.

## Analyse a time selection

Drag across the REAPER timeline to make a **time selection**, stop playback and use the assistant normally. Analyse tracks, balance, processor learning, master analysis, rendered meter readings and optimization use only that interval. Before and after passes use identical bounds. If you change the selection between a measured preview and Apply, preview again. Rollback still works after you move or clear the selection.

A time selection controls what gets measured. Fader, pan and plugin edits still apply throughout the project. Separate loop points, selected items and named regions do not define the range. Live parameter displays can include earlier audio, so use a rendered meter reading for the selection. Very short selections may lack enough audio for loudness or spectrum measurements.

Clear the selection to restore whole-project track and FX analysis and the first 30 seconds for rendered meters.

## Run a meter-guided mix

Use the standalone installer above to install MeterProbe and the companion. Save the project, disable automation writes, stop REAPER and leave the mixer and project tab unchanged during a run. Insert your processor in the normal FX chain.

1. Click **Run assistant** or press Enter with **Optimize Michelangelo on master using YodoPinkMeter=90**. The first request calibrates the reference reader automatically. For a numbered track try **Optimize Michelangelo on track 2 using YodoPinkMeter=88..93**. The objective always measures the final master output.
2. Wait for the report. The assistant writes the actual REAPER FX controls and checks them by reading them back. It restores rejected trials automatically. Open the processor to see the retained knob positions, play the mix, tweak the settings or save a preset in REAPER. There is no acceptance step. **Preview with Codex** is optional for ordinary single moves and mixer requests.
3. Click **Roll back** once to undo all retained edits from this run. Do this before tweaking the settings or making another assistant edit. The assistant refuses to overwrite a changed mixer or processor. If interrupted, inspect the settings and rollback report. REAPER undo history is the fallback for an unconfirmed write.

**Read meter YodoPinkMeter** reports the reference AVG. **Remember: YodoPinkMeter=88..93** stores a target for **Optimize Michelangelo on master using YodoPinkMeter**. Explicit target values take precedence. Meter readings and writes run locally. During optimization, Codex receives the eligible processor moves, numeric measurements and trial results. The companion retains changes that pass its measured acceptance checks.

After reading the YodoPinkMeter AVG, ask **Please improve this score to 95% using Michelangelo on master**. The assistant measures a fresh baseline over the current time selection, tries up to six adjustments, and reports the measured final score and whether it reached the target. An explicit command such as **Optimize Michelangelo on master using YodoPinkMeter=95..100** works without a prior reading.

### Ask for the score on the master

Try **OK. Can you read the meter plugin score on the master track?** The assistant checks enabled master FX before answering. With multiple meters, specify the name or use **Read master meter FX 2**. A recognized numeric score parameter comes directly from REAPER and may hold its last value when stopped. Otherwise, stop playback so the assistant can calibrate a supported VST3 or Audio Unit meter on first use and measure the final master render. The report identifies the source. A default meter instance can differ from a customized instance or a meter placed before other effects.

Use **Teach master meter FX 2** to remember a preferred meter by its REAPER name. For a specific reading, use **Teach master meter FX 2 parameter 3** for the third exposed REAPER parameter or **Teach master meter FX 2 output ocr0** for a learned output. Substitute the actual FX slot and parameter or output ID. If the installed VST3 or Audio Unit has a different filename, use **Teach master meter FX 2 as MyMeter** with the trusted bundle name without its extension. The last successful selection is stored in `~/Documents/REAPER Media/YodoMixAssist/Skills/Master meter.json`. Read requests take fresh measurements and never adjust the mix.

### Teach a third-party meter

- Enter **Learn meter Airwindows Meter** using the installed bundle name without the extension. MeterProbe searches the user and system Library/Audio/Plug-Ins folders, preferring VST3 and falling back to Audio Units in Components. Rebuild MeterProbe with the full source installer for Audio Unit support. Only use trusted plugins. A new process hosts a fresh default stereo effect for each signal without opening an audio output. Multi-plugin shells, instruments, VST2-only plugins and non-stereo I/O are unsupported. This tests a copy of the meter at its defaults, so settings on an existing meter instance do not carry over.
- **Give me the Airwindows Meter score for the time selection** checks the master chain and reuses the learned profile even when REAPER omits the VST3 prefix. If the profile is missing, the assistant attempts calibration automatically. The report identifies the bundle and profile. A saved profile with no detectable output cannot provide a score.
- Calibration uses silence, stepped 1 kHz levels, pink and white noise, isolated channels, inverted stereo, transients and repeat trials. The host samples exposed values every half second. It captures its own editor for local Apple Vision number recognition and changing bar detection. Allow macOS capture access if requested. Some native or GPU editors do not support snapshots.
- Enter **Read meter Airwindows Meter** to see raw values by output ID. Consult the profile and example editor PNG under `~/Documents/REAPER Media/YodoMixAssist/Skills/Meters/`. For a missed indicator, try **Learn meter MyMeter bar 0.1 0.2 0.7 0.1** or **Learn meter MyMeter needle 0.2 0.2 0.6 0.5**. Replace the four numbers with left, top, width and height as fractions of the editor. Bars should fill rightward or upward. A needle needs a bottom-centre pivot and a plain background. Rerun calibration after an update or layout change.
- Only a monotonic level response that passes a repeat and a held-out level check can guide third-party edits. Other readings are experimental. For example **Optimize Michelangelo on master using YodoPinkMeter=88..93, MyMeter:ocr0=-20..-16** uses a second learned output. Substitute a validated output ID. Third-party targets are equivalent sine input levels from −36 to −6 dBFS. They are neither LUFS nor a general calibration of all meter modes. The reader repeats each third-party measurement and rejects inconsistent results.

### What gets measured and saved

Each candidate uses a temporary stereo WAV of the full time selection, or up to the first 30 seconds when there is no selection, with REAPER render postprocessing skipped. The WAV is removed when the measurement completes. Select a representative passage. MeterProbe computes the YodoPinkMeter AVG using the [pinned GPLv3 reference DSP](https://github.com/johandoornenbal/YodoPinkMeter/tree/bb4d573da34486693176a9608415e407470cb99f), fetched and checksum-verified by CMake. It does not poll the live window. Different playback intervals, settings or plugin versions can yield different scores.

A run tries up to six 1% moves with a 3% limit per control. Codex chooses each move using the controls and measured trial results. The companion retains moves only when combined distance improves by more than 0.25, no target gets worse, sample peaks stay below full scale, stereo correlation drops by at most 0.02 and crest factor drops by at most 0.5 dB versus baseline. These are sample-based checks. Listen before committing a preset. The requested score may be unreachable.

The meter workflow stores processor observations under `YodoMixAssist/Skills/Processors/` in REAPER Media and appends run reports to `YodoMixAssist/Lessons.txt`. Existing preferences, single-move observations and the separate lesson log stay in their original locations. The rollback record stays local in Application Support and survives restarting REAPER.

## Run a request or teach a preference

Update both the plugin and companion using the commands below. Save the project, stop playback, clear solos and disable automation writes before mix requests. Keep the same project open and unchanged until the request finishes.

| Type this and press Enter | What happens |
| --- | --- |
| What does LUFS mean? | Codex answers general questions without reading tracks or rendering audio. |
| Remember: prefer gentle cuts and explain changes briefly | Saves guidance for later requests across projects. Use **show preferences** to review it or **forget preferences** to clear it. |
| Balance the tracks | Measures the mix and applies validated changes immediately. Play the session to hear them. Click **Preview with Codex** instead of pressing Enter for manual review. |
| Roll back | Restores the latest assistant edit, including all fader and pan moves in that request or all retained processor moves. **Undo** and **revert** also work. |
| Learn all controls of Michelangelo on master | Runs temporary trials on eligible continuous controls. Each trial moves one control by 1% of its range, measures the output and restores it before continuing. |

For general requests, the assistant reads the active REAPER session through the bridge before routing the request. The model sees track and FX names, mixer settings and saved preferences when available. The app installs its Codex routing instructions as `reaper-skill.md` in `~/Library/Application Support/YodoMixAssist/` and loads them with each request. Direct prompts such as **Is Michelangelo loaded on Track 1?** and **Show the FX chain on master** query REAPER and report the live slot and status without a model call. Classification can be wrong. Use Preview when unsure. Preferences guide the model and cannot change the companion's limits. A request to analyse the session runs a local report. A general question does not inherit measurements from the previous report.

A sweep can take many full renders. It skips previously measured controls for the same plugin name and layout. Repeat the command to resume. Each result describes one operating point with the current source and downstream effects. It cannot characterize every setting, mode or control interaction. If a trial is interrupted, check the control and try **roll back** before continuing.

The companion keeps one rollback record across projects in its application support directory. The record survives a restart. Rollback checks project name, track IDs, mixer state and, for FX, the control layout and values. If the state has changed or a write fails, inspect the project and REAPER undo history. Completed sweeps preserve the previous rollback record. Rolling back leaves the measured lessons intact.

## Choose a Codex model

In the standalone app, open **Assistant** and choose a Codex model and reasoning effort. These settings are stored for the app. Reference EQ uses local measurements without model calls. The following settings also apply to the legacy VST interface.

- **Model** starts at CLI default. Pick a model or type a model ID and press Return. The installer reads the installed Codex CLI catalog and falls back to its bundled list if needed. Availability depends on your account. Refresh the list after updating Codex by rerunning the companion installer and reopening the editor.
- **Reasoning** offers Default and the supported choices among Low, Medium, High and Extra High. For an unknown model the CLI validates support. Default leaves the effort unset. Higher effort may take longer.
- **Last request** shows the model and effort reported by the Codex CLI startup banner for that preview. The CLI cannot independently confirm backend routing. Missing model metadata displays “Model unreported”. Scan, Analyse and Apply run locally.

Settings are saved with the plugin instance in the REAPER project. Changing a setting clears the pending proposal. Preview again before applying. Both mixer and FX previews use the same choices. The companion retains its isolated CLI configuration and never edits your Codex preferences.

## Learn a track or master plugin

1. Open a saved project, stop transport, clear solos and disable automation writes. Insert the plugin on an audible track. For a full mix use the normal master FX chain. Scan tracks lists the master chain first. Take FX and monitoring FX are excluded.
2. Try **Learn Michelangelo on the master track, first plugin. Document the lessons. Improve the EQ and consider subtle saturation. Aim for 90% on the pink meter.** Use the name shown in REAPER. If several tracks have that plugin, specify a track number or select one track. Give repeated instances on a single track distinct names.
3. Preview reads the FX controls and runs a local spectrum and loudness analysis. Codex can propose one continuous control move of up to 3% of full travel. Review the track, plugin, control, current display and normalized target. A percentage of travel is different from dB. Small moves can still sound dramatic. No changes are made during preview.
4. **Apply changes** verifies the session, slot, plugin name, parameter layout and values, then writes one control and checks the result. Keep the project stopped and unchanged during both passes. If measurement fails after the write, the edit may remain. Use REAPER Undo to revert.
5. Preview again to use the previous response. Learning means reusing measured changes in octave levels, loudness and peaks for the same plugin name and control layout. It does not train a model or isolate the plugin from downstream processing. Different settings, source material and automation can change the result. Listen and compare at matched levels.

**Master FX** use two dry runs per measurement, one for loudness and one for spectrum. REAPER may mark the project modified during analysis. A unique master match works with “this track” even if a numbered track is selected. If the same plugin is on multiple buses, specify “on the master” or “on track 2”. To distinguish repeated instances use “FX 1” or “FX 2” with the name.

**Lesson log** — Include “document the lessons” in your request to append a dated entry to `~/Documents/REAPER Media/YodoMixAssist Lessons.txt`. Preview records the baseline, exposed controls and previous observations for the same plugin layout. Applying that preview adds the verified control move, before/after LUFS, pink estimates and octave changes after successful measurement. Allow Documents access if macOS asks. This optional text file is separate from the local learning history. Delete it independently if needed.

**Pink estimate** uses the weighting and warm target from [YodoPinkMeter](https://github.com/johandoornenbal/YodoPinkMeter/blob/main/Source/MeterDSP.h) with the bridge's coarser octave bands. It needs six usable bands. The actual playback AVG uses 30 bands and clears on stop. Check AVG during playback with the meter after the plugin. A 90% target is guidance, never a guaranteed result.

Only enabled, online track FX with up to 256 controls are inspected. Apply requires a verified 0–1 native range and skips known toggles, stepped parameters and utility controls. Some plugins expose no usable controls. Avoid editing the FX chain during review, especially swapping identically named instances.

The companion stores measurements in `~/Documents/REAPER Media/YodoMixAssist Skills.json` and preferences in `YodoMixAssist Preferences.json` beside the lesson log. If the skills file is absent, it imports the old `~/Library/Application Support/YodoMixAssist/fx-observations.json` history on the next save. To clear measurements, replace the skills file contents with `[]` while REAPER is closed. A named FX preview sends Codex the instruction, track label, plugin name, parameter labels and values, numerical measurements each measured control’s latest response and up to 12 detailed matching observations. Raw audio and plugin state chunks stay out of the prompt.

## REAPER setup for the legacy VST

Open REAPER, rescan if the **Analyse tracks** button is missing, and enable **Send all keyboard input to plug-in** in the FX list if REAPER takes your keystrokes.

## Balance a session

1. Save your project. Stop playback, clear solos and leave the project active. Use at least two unmuted tracks containing audio. Disable automation writes.
2. Type **Can you please balance the tracks?** and click **Preview with Codex** for review. Enter applies the changes immediately. Shift+Enter inserts a line. No separate scan is needed.
3. REAPER measures post-FX, post-fader track outputs with a render dry run over the selection or, if empty, the whole project. Allow time for this to finish. TwelveTake temporarily creates analyzer tracks and sends, then removes them. Avoid editing, switching tabs or starting playback during analysis.
4. Review the proposed values and scroll down for measurements. A plain balance request can produce a labelled local fallback if Codex proposes no edits. It trims louder non-folder tracks toward the median integrated LUFS by at most 3 dB, ignoring differences under 0.5 LU. This is a starting point for listening. Folder outputs include their children.
5. Click **Apply changes** to commit the reviewed edits. Measured previews run another dry run after applying and show the actual integrated LUFS before and after each track. If the second measurement fails the fader changes remain applied. REAPER Undo reverses edits individually.

**Analyse tracks** runs locally without Codex. The report includes integrated LUFS, RMS, sample and true peaks, octave-band levels, stereo correlation and left-minus-right balance (positive means louder left). Missing or undefined values show as n/a. If the analyzer is unavailable rerun the companion installer with REAPER closed. The next mix edit preview after analysis measures again for fresh data. **Scan tracks** skips measurements. Direct requests such as “Lower track 1 by 2 dB” can still use the quick preview without rendering. Balance, loudness, spectrum and stereo prompts trigger measurement automatically.

**Apply changes** stays disabled for reports, advice, unchanged values and incomplete previews. Look for **REVIEW** and concrete targets before applying. If a track is silent, check the media, mute state and routing. A balance request needs usable LUFS readings.

## Optional legacy VST installation

1. Open REAPER once so it creates its configuration folders, then quit it. Use a standard REAPER installation and a native Apple Silicon Terminal. Install [Homebrew](https://brew.sh) if needed. If Xcode Command Line Tools are missing, run `xcode-select --install` and finish the installer.
2. Unzip the source download. In Terminal type `cd ` with a space, drag the extracted YodoMixAssist folder into Terminal and press Return. You should see CMakeLists.txt when you run `ls`.
3. Install missing tools. Skip the Codex installation if you already have a recent Codex CLI.

```bash
brew install cmake uv
brew install --cask codex
codex login
codex login status
```

Choose **Sign in with ChatGPT** and use your existing eligible account. Verify that the status mentions ChatGPT. An API-key login is rejected. This is a separate local login with your account's Codex usage limits. It does not import this conversation.

4. With REAPER closed, run both installers from the project directory.

```bash
bash scripts/build-sign-install-mac.sh
bash scripts/setup-assistant-mac.sh
```

The first script fetches JUCE 8.0.12, builds and tests the arm64 VST3, ad-hoc signs it, verifies the signature and installs it at `~/Library/Audio/Plug-Ins/VST3/YodoMixAssist.vst3`. The first build can take several minutes. As with AirConsoleR, you can pass `-DJUCE_PATH=/absolute/path/to/JUCE` or set YODOMIXASSIST_BUILD_DIR and YODOMIXASSIST_INSTALL_DIR. For plugin-only use without MeterProbe, with a prebuilt extracted GitHub Actions bundle, replace the first command with `bash scripts/build-sign-install-mac.sh --install-only "/path/to/YodoMixAssist.vst3"`. You still need the companion setup script and companion folder.

The second script creates a private Python 3.12 environment under `~/Library/Application Support/YodoMixAssist`, installs TwelveTake REAPER MCP 1.17.1 and its REAPER bridge and analyzer, and enables the bridge at startup through a marked block in REAPER's Scripts/__startup.lua. Back up any existing custom startup script first. The bridge is a local automation interface shared with other local clients. Only use trusted scripts and MCP clients.

## First session with the legacy VST

1. Launch REAPER. Make a **test project** with two tracks named **Lead Vocal** and **Guitar L**, initially at 0 dB and centred. Save it. Keep this project active and transport stopped. Use normal stereo balance and disable automation writes.
2. From the same Terminal directory, run the read-only connection check.

```bash
bash scripts/setup-assistant-mac.sh --check
```

Expect a ChatGPT login status and a JSON response with both track names. No mixer changes or AI request are made by this check.
3. In the master track FX window, add **VST3: YodoMixAssist (Doornenbal Audio)**. Rescan VSTs in REAPER preferences if missing. Click **Scan tracks** and confirm the project and track list.
4. Type **Lower Lead Vocal by 1.5 dB and pan Guitar L 30% left.** Click **Preview with Codex**. Review all values in the scrollable preview. Expect Lead Vocal at −1.50 dB and Guitar L at 30% L. If the result is wrong, click **Clear** or revise the request.
5. Click **Apply changes** once. Leave the project and plug-in window open until the result appears. Confirm both changes in REAPER, then play the session. Use REAPER's undo history for individual edits. Clear only discards a preview.

## How this version works

- Audio passes through unchanged. The two master needles display sample peaks in dBFS. The companion analyses audio locally. Codex receives numerical measurements for measured previews and cannot listen to your mix.
- Scan reads the active REAPER project locally through TwelveTake MCP over stdio. Preview sends Codex the instruction, track names, indices, fader and pan values, mute and solo status, plus available measurements for measured previews. Avoid confidential names or prompts. No audio files, project paths or audio buffers are included in the prompt.
- Mixer previews accept up to eight track volume (−60 to +6 dB, maximum 6 dB per move) and pan edits. Named FX previews use a separate single-control plan and leave faders and pan alone. Master fader and pan edits, automation and routing changes are excluded.
- Apply checks the active project name, track IDs, order and mixer state, then checks transport and each target and reads back the result. Edits are sequential. If one fails, earlier changes may remain. Stop and inspect REAPER's undo history before trying again. Do not switch tabs, reorder tracks or start playback during Apply.
- One helper request runs at a time. Closing the window does not cancel a running request. Request files are normally deleted after the reply. A crash or early close can leave JSON data in the companion directory.

## Troubleshooting

If setup cannot find a tool, run `bash scripts/setup-assistant-mac.sh --doctor`. It reports the executable paths and versions without installing anything. It checks Homebrew, local user directories and the Codex app bundle in addition to PATH. If a tool is elsewhere, set its absolute path for this Terminal session, for example `export YODO_CODEX_BIN="/actual/path/to/codex"` or `export YODO_UV_BIN="/actual/path/to/uv"`. Repeat the check, then run setup with REAPER closed. You can sign in through `"$HOME/Library/Application Support/YodoMixAssist/codex" login` after setup even when your Terminal cannot find Codex by name.


- **Bridge timeout** — Restart REAPER. In Actions, look for reaper_mcp_bridge.lua. If the bridge is not running, load it from REAPER's Scripts folder and run it once. Do not start a second copy. Check that the project contains tracks.
- **Codex failed** — Verify `codex login status`, account limits and connectivity. Update with `brew upgrade --cask codex` if installed via Homebrew, then rerun the companion installer with REAPER closed.
- **Session changed** — Stop playback, scan and preview again. Avoid tracks with active volume or pan automation.
- **Remove** — Quit REAPER. Run `"$HOME/Library/Application Support/YodoMixAssist/venv/bin/twelvetake-reaper-mcp" --remove-autostart` if no other projects need the bridge. Move the VST3 and companion directory to Trash. The shared TwelveTake Lua script and JSFX remain installed.

## Verification and dependencies

The Linux VST3 build and CTest check bit-identical stereo float and double audio and editor creation. Run `"$HOME/Library/Application Support/YodoMixAssist/venv/bin/python" tests/test_session.py -v` from the source directory to exercise the real MCP server with simulated REAPER and Codex. The screenshot uses a test signal and simulated responses. The new measurement workflow still needs a live REAPER test on macOS.

The meter and installation workflow follow Doornenbal Audio's AirEq and AirConsoleR. [JUCE licensing](https://juce.com/legal/juce-8-licence/), [TwelveTake REAPER MCP](https://github.com/TwelveTake-Studios/reaper-mcp), [Codex CLI](https://github.com/openai/codex) and [Codex account eligibility](https://help.openai.com/en/articles/11369540-codex-in-chatgpt) apply separately.
