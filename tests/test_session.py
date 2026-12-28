"""Use the published TwelveTake stdio server with simulated REAPER and Codex."""
import json
import math
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest
from shutil import copy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "companion"))
import assist
import fx_learning as fx


class Session(unittest.TestCase):
    def test_fx_limits_and_pink(self):
        ctrl = dict(name="Saturation",normalized=.5,toggle=False)
        for changes in (dict(toggle=True),dict(steps=5),dict(name="Bypass"),dict(name="Program")):
            with self.assertRaises(ValueError):
                fx.validate(dict(params=[dict(ctrl,**changes)]),0,.01)
        for index,delta in [(-1,.01),(True,.01),(0,.04),(0,math.nan),(0,0)]:
            with self.assertRaises(ValueError):
                fx.validate(dict(params=[ctrl]),index,delta)
        self.assertTrue(fx.matches("Use the Nova plugin","VST3: Nova (TDR)"))
        self.assertFalse(fx.matches("pink meter","VST3: Pink Meter"))
        self.assertIsNone(fx.pink(dict(bands=[])))
        flat = [dict(hz=125*2**i,dbfs=-30) for i in range(7)]
        self.assertEqual(fx.pink(dict(bands=flat)),100.)
        flat[4]["dbfs"] += 12
        self.assertLess(fx.pink(dict(bands=flat)),90)

    def test_codex_settings(self):
        self.assertEqual(assist.options({}),[])
        self.assertEqual(assist.options(dict(model="test-model",effort="xhigh")),
                         ["--model","test-model","-c",'model_reasoning_effort="xhigh"'])
        for request in [dict(model="--help"),dict(model="a b"),dict(effort="weird")]:
            with self.assertRaises(ValueError):
                assist.options(request)
        self.assertEqual(assist.catalog({"models":[
            dict(slug="visible",supported_reasoning_levels=[dict(effort="medium")]),
            dict(slug="private",visibility="hide")]}),{"visible":["medium"]})
        self.assertEqual(assist.run_info("user\nmodel: spoofed"),{})
        self.assertEqual(assist.run_info("OpenAI Codex v1\n--------\nmodel: real\nreasoning effort: high\n--------\nuser\nmodel: spoof"),
                         dict(model="real",effort="high"))

    def test_bounds(self):
        for index, field, value in [(-1,"pan",0),(0,"pan",1.01),(0,"volume_db",7),
                                    (0,"volume_db",-10),(0,"delete",1),(0,"pan",math.nan)]:
            with self.assertRaises(ValueError):
                assist.validate([dict(index=index,field=field,value=value)], [dict(volume_db=0,pan=0)])

    def test_balance_exclusions(self):
        tracks = [dict(index=i, muted=False, soloed=False, is_folder=False, volume_db=0.)
                  for i in range(2)]
        levels = [dict(integrated_lufs=-12), dict(integrated_lufs=-21)]
        for key in ("muted", "soloed", "is_folder"):
            tracks[0][key] = True
            self.assertEqual(assist.rough_balance(tracks, levels), [])
            tracks[0][key] = False
        levels[0]["silent"] = True
        self.assertEqual(assist.rough_balance(tracks, levels), [])
        levels[0] = dict(integrated_lufs=-20.8)
        self.assertEqual(assist.rough_balance(tracks, levels), [])

    def test_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("assist.py", "reaper-skill.md", "meters.py", "intent.json", "schema.json", "fx_learning.py", "fx_schema.json"):
                copy(ROOT / "companion" / name, root)
            fake = root / "codex"
            fake.write_text("""#!/bin/sh
if [ "$1" = login ]; then echo "Logged in using ChatGPT"; exit 0; fi
echo "OpenAI Codex v1" >&2
echo "--------" >&2
echo "model: fixture-model" >&2
echo "reasoning effort: high" >&2
echo "--------" >&2
echo "$@" > "$REAPER_BRIDGE_DIR/codex-args"
input=$(cat)
while [ "$1" != "-o" ]; do shift; done
if echo "$input" | grep -q "Classify"; then
    echo "$input" | grep -q "REAPER bridge workflow" || exit 9
    echo "$input" | grep -q '"location": "Master"' || exit 10
    if echo "$input" | grep -q 'capital of France'; then
        echo "$input" | grep -q 'reply briefly' || exit 8
        echo '{"intent":"chat","answer":"Paris"}' > "$2"
        exit 0
    fi
    echo '{"intent":"edit","answer":""}' > "$2"
    exit 0
fi
if echo "$input" | grep -q 'You are reviewing one named REAPER'; then
    echo "$input" | grep -q 'Saturation' || exit 6
    echo "$input" | grep -q 'pink_estimate' || exit 7
    summary=trial
    if echo "$input" | grep -q 'band_change_db'; then summary=learned; fi
    printf '{"summary":"%s","parameter":0,"delta":0.01}' "$summary" > "$2"
    exit 0
fi
if echo "$input" | grep -q 'please balance the tracks'; then
    echo "$input" | grep -q 'integrated_lufs' || exit 5
    echo '{"summary":"No proposed changes","edits":[]}' > "$2"
    exit 0
fi
echo '{"summary":"Lower vocal and pan left","edits":[{"index":0,"field":"volume_db","value":-2},{"index":0,"field":"pan","value":-0.3}]}' > "$2"
""")
            fake.chmod(0o700)
            track = dict(name="Lead Vocal",index=0,volume_db=0.,pan=0.,guid="ABC",muted=False,soloed=False)
            fixture=os.getenv("YODO_CAPTURE")
            if fixture:
                folder=root/"Library/Application Support/YodoMixAssist"
                folder.mkdir(parents=True)
                for name in ("assist.py", "reaper-skill.md", "meters.py", "intent.json", "schema.json", "fx_learning.py", "fx_schema.json", "codex"):
                    copy(root/name,folder)
                (folder/"venv").symlink_to(sys.prefix)
            guitar=dict(track,index=1,name="Guitar L",guid="B")
            plugin="VST3: Michelangelo (Test)"
            knob=dict(index=0,name="Saturation",display="50%",normalized=.5,toggle=False)
            master=dict(track,index=-1,guid="MASTER",name="Master",fx_names=["YodoMixAssist"])
            master_passes=[]
            fx_writes=[]
            measures = []
            writes = []
            stop = threading.Event()
            playback = [0]
            selection = [0,0]
            master_ranges = []

            def bridge():
                while not stop.wait(.01):
                    for path in root.glob("request_*.json"):
                        try:
                            data=json.loads(path.read_text())
                        except (OSError,ValueError):
                            continue
                        path.unlink(missing_ok=True)
                        f,args=data["func"],data["args"]
                        result={"ok":True,"id":data["id"]}
                        if f=="GetBridgeVersion": result.update(version="1.17.1")
                        elif f=="GetAllTracksInfo": result.update(tracks=[track,guitar])
                        elif f=="GetTrackInfo": result.update(info=master if args[0]==-1 else [track,guitar][args[0]])
                        elif f=="GetTrackFXList":
                            result.update(fx=[dict(name=plugin,index=0,enabled=True,offline=False)])
                        elif f=="GetFXParams":
                            result.update(fx_name=plugin,total=1,truncated=False,params=[knob])
                        elif f=="TrackFX_GetParam":
                            result.update(min=0,max=1,value=knob["normalized"])
                        elif f=="TrackFX_SetParam":
                            fx_writes.append(args)
                            knob.update(normalized=args[3],display="51%")
                            result.update(ret=True)
                        elif f=="GetSelectedTracks":
                            result.update(tracks=[])
                        elif f in ("MeasureLoudness","MeasureSpectrum"):
                            master_ranges.append(args[2:4])
                            master_passes.append((f,args[0]))
                            if f=="MeasureLoudness":
                                result.update(integrated_lufs=-15+knob["normalized"],true_peak_dbtp=-2)
                            else:
                                result.update(bands=[dict(hz=125*2**j,dbfs=-23-j*j*.45+knob["normalized"]*j) for j in range(7)])
                        elif f=="MeasureTracks":
                            measures.append(args)
                            result.update(tracks=[dict(track_index=i,integrated_lufs=(-14 if i==0 else -22)+t["volume_db"],
                                rms_dbfs=-19,sample_peak_dbfs=-4,true_peak_dbtp=-3.7,correlation=.85,balance_db=.2,
                                bands=[dict(hz=125*2**j,dbfs=-23-j*j*.45+knob["normalized"]*j) for j in range(7)]) for i,t in enumerate([track,guitar])])
                        elif f=="GetProjectName": result.update(name="Test.rpp")
                        elif f=="GetSet_LoopTimeRange":
                            result.update(ret=selection if args[:2]==[False,False] else [])
                        elif f=="GetPlayState": result.update(ret=playback[0])
                        elif f=="SetMediaTrackInfo_Value":
                            writes.append(args)
                            if args[1]=="D_PAN": track["pan"]=args[2]
                            else: track["volume_db"]=20*math.log10(args[2])
                        else: result.update(ok=False,error=f)
                        path.with_name(path.name.replace("request","response")).write_text(json.dumps(result))

            def run(**request):
                path=root / "input.json"
                path.write_text(json.dumps(request))
                proc=subprocess.run([sys.executable,str(root/"assist.py"),str(path)], timeout=25,
                                    env=dict(os.environ,HOME=tmp,REAPER_BRIDGE_DIR=tmp), capture_output=True,text=True)
                result=json.loads(path.read_text())
                self.assertTrue("text" in result or "error" in result, proc.stderr)
                return result

            thread=threading.Thread(target=bridge,daemon=True)
            thread.start()
            try:
                if fixture:
                    self.assertEqual(sys.platform, "linux")
                    subprocess.run([fixture,"YodoMixAssist.png","--fixture"],timeout=20,check=True,
                                   env=dict(os.environ, HOME=tmp, REAPER_BRIDGE_DIR=tmp))
                    self.assertFalse(writes)
                    return
                self.assertIn("Lead Vocal",run(action="scan").get("text",""))
                response=run(action="preview",prompt="Lower lead vocal and pan left",model="requested-model",effort="high")
                self.assertEqual(response.get("codex"),dict(model="fixture-model",effort="high"),response)
                self.assertIn('--model requested-model -c model_reasoning_effort="high"',(root/"codex-args").read_text())
                self.assertIn("plan",response,response)
                plan=response["plan"]
                self.assertEqual(len(plan["edits"]),2)
                track["guid"]="different"
                self.assertIn("changed",run(action="apply",plan=plan)["error"])
                track["guid"]="ABC"
                playback[0]=5
                self.assertIn("Stop transport",run(action="apply",plan=plan)["error"])
                playback[0]=0
                self.assertFalse(writes)
                result=run(action="apply",plan=plan)
                self.assertIn("verified 2",result.get("text",""),result)
                self.assertEqual(len(writes),2)
                self.assertAlmostEqual(track["volume_db"],-2.)
                self.assertAlmostEqual(track["pan"],-.3)
                self.assertFalse(measures)
                local=run(action="analyse")
                for expected in ["125 Hz","RMS","LUFS","Peak","Correlation","L-R"]:
                    self.assertIn(expected, local.get("text",""), local)
                self.assertTrue(measures[0][0]["spectrum"])
                self.assertNotIn("start_time",measures[0][0])
                selection[:] = [12.25,18.75]
                request=dict(action="preview",prompt="Can you please balance the tracks?")
                playback[0]=1
                self.assertIn("Stop REAPER",run(**request)["error"])
                playback[0]=0
                response=run(**request)
                self.assertIn("Local balance",response.get("text",""),response)
                self.assertEqual(len(writes),2)
                self.assertEqual(response["plan"]["edits"],[dict(index=0,field="volume_db",value=-5)])
                self.assertIn("Time selection 12.250–18.750",response["text"])
                selection[:] = [0,0]
                self.assertIn("selection changed",run(action="apply",plan=response["plan"])["error"])
                self.assertEqual(len(writes),2)
                selection[:] = [12.25,18.75]
                comparison=run(action="apply",plan=response["plan"])
                self.assertIn("-16.00 → -19.00",comparison.get("text",""),comparison)
                self.assertEqual(len(measures),3)
                track["muted"]=True
                response=run(**request)
                self.assertEqual(response["status"],"NO CHANGES")
                self.assertFalse(response.get("plan"))
                track.update(muted=False,fx_names=[plugin,"VST3: Pink Meter"])
                request=dict(action="preview",model="second-model",effort="medium",prompt="Learn the Michelangelo plugin on this track. Use the Michelangelo EQ to improve the mix. It has saturation as well. Pink meter target 90 %")
                response=run(**request)
                self.assertIn('--model second-model -c model_reasoning_effort="medium"',(root/"codex-args").read_text())
                self.assertIn("trial",response.get("text",""),response)
                self.assertIn("Saturation",response["text"])
                self.assertIn("Pink estimate",response["text"])
                review=response["plan"]
                self.assertFalse(fx_writes)
                knob["normalized"]=.6
                self.assertIn("Unexpected FX",run(action="apply",plan=review)["error"])
                knob["normalized"]=.5
                playback[0]=1
                self.assertIn("Stop REAPER",run(action="apply",plan=review)["error"])
                playback[0]=0
                self.assertFalse(fx_writes)
                result=run(action="apply",plan=review)
                self.assertIn("Saved this track response",result.get("text",""),result)
                self.assertEqual(fx_writes,[[0,0,0,.51]])
                self.assertEqual(len(writes),3)
                self.assertIn("learned",run(**request)["text"])
                guitar["fx_names"]=[plugin]
                self.assertIn("select its track",run(**request)["error"])
                self.assertEqual(len(fx_writes),1)
                master["fx_names"]=[plugin,"YodoMixAssist"]
                track["fx_names"]=[]
                guitar["fx_names"]=["YodoPrinceton"]
                prompt="Learn the Michelangelo plugin on this track. Document your learned lessons in REAPER Media."
                response=run(action="preview",prompt=prompt)
                self.assertIn("Master FX 1",response.get("text",""),response)
                lessons=root/"Documents"/"REAPER Media"/"YodoMixAssist Lessons.txt"
                self.assertIn("Saturation",lessons.read_text())
                self.assertIn("Baseline",lessons.read_text())
                self.assertEqual(len(fx_writes),1)
                master["volume_db"]=-2
                self.assertIn("changed",run(action="apply",plan=response["plan"])["error"])
                master["volume_db"]=0
                result=run(action="apply",plan=response["plan"])
                self.assertIn("Lessons saved",result.get("text",""),result)
                self.assertEqual(fx_writes[-1],[-1,0,0,.52])
                self.assertEqual(master_ranges, [selection]*4)
                for args in measures[1:]:
                    self.assertEqual([args[0]["start_time"],args[0]["end_time"]],selection)
                self.assertEqual(master_passes,[("MeasureLoudness",-1),("MeasureSpectrum",-1)]*2)
                self.assertIn("Measured change",lessons.read_text())
                self.assertIn("51.000% to 52.000%",lessons.read_text())
                track["fx_names"]=[plugin]
                response=run(action="preview",prompt="Learn Michelangelo on the master track, first plugin")
                self.assertEqual(response["plan"]["fx"]["track_index"],-1)
                self.assertEqual(len(fx_writes),2)
                media = lessons.parent
                skills = media / "YodoMixAssist Skills.json"
                self.assertEqual(len(json.loads(skills.read_text())), 2)
                self.assertEqual(run(action="ask", prompt="Remember: reply briefly")["status"], "SAVED")
                counts = len(measures), len(master_passes), len(fx_writes), len(writes)
                answer = run(action="ask", prompt="What is the capital of France?", measure=True)
                self.assertEqual(answer.get("text"), "Paris", answer)
                self.assertEqual(counts, (len(measures), len(master_passes), len(fx_writes), len(writes)))
                result = run(action="ask", prompt="Learn Michelangelo on master")
                self.assertEqual(result.get("status"), "APPLIED", result)
                self.assertAlmostEqual(knob["normalized"], .53)
                knob["normalized"] = .55
                self.assertIn("Unexpected FX", run(action="ask", prompt="roll back")["error"])
                knob["normalized"] = .53
                self.assertEqual(run(action="ask", prompt="roll back")["status"], "RESTORED")
                self.assertAlmostEqual(knob["normalized"], .52)
                track.update(volume_db=-3.1234, pan=.12)
                result = run(action="ask", prompt="Lower lead vocal and pan left")
                self.assertEqual(result.get("status"), "APPLIED", result)
                self.assertAlmostEqual(track["pan"], -.3)
                skills.write_text("[]")
                sweep = dict(action="ask", prompt="Learn all controls of Michelangelo on master")
                result = run(**sweep)
                self.assertEqual(result.get("status"), "LEARNING", result)
                self.assertAlmostEqual(knob["normalized"], .52)
                self.assertEqual(len(json.loads(skills.read_text())), 1)
                count = len(fx_writes)
                self.assertIn("0 unmeasured", run(**sweep)["text"])
                self.assertEqual(len(fx_writes), count)
                track["pan"] = .4
                self.assertIn("changed", run(action="ask", prompt="undo")["error"])
                track["pan"] = -.3
                result = run(action="rollback")
                self.assertEqual(result.get("status"), "RESTORED", result)
                self.assertAlmostEqual(track["volume_db"], -3.1234)
                self.assertAlmostEqual(track["pan"], .12)
                self.assertIn("No saved", run(action="ask", prompt="undo")["error"])
            finally:
                stop.set()
                thread.join()


if __name__=="__main__":
    unittest.main()
