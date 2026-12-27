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


class Session(unittest.TestCase):
    def test_bounds(self):
        for index, field, value in [(-1,"pan",0),(0,"pan",1.01),(0,"volume_db",7),
                                    (0,"volume_db",-10),(0,"delete",1),(0,"pan",math.nan)]:
            with self.assertRaises(ValueError):
                assist.validate([dict(index=index,field=field,value=value)], [dict(volume_db=0,pan=0)])

    def test_session(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in ("assist.py", "schema.json"):
                copy(ROOT / "companion" / name, root)
            fake = root / "codex"
            fake.write_text("""#!/bin/sh
if [ "$1" = login ]; then echo "Logged in using ChatGPT"; exit 0; fi
cat >/dev/null
while [ "$1" != "-o" ]; do shift; done
echo '{"summary":"Lower vocal and pan left","edits":[{"index":0,"field":"volume_db","value":-2},{"index":0,"field":"pan","value":-0.3}]}' > "$2"
""")
            fake.chmod(0o700)
            track = dict(name="Lead Vocal",index=0,volume_db=0.,pan=0.,guid="ABC",muted=False,soloed=False)
            fixture=os.getenv("YODO_CAPTURE")
            if fixture:
                folder=root/"Library/Application Support/YodoMixAssist"
                folder.mkdir(parents=True)
                for name in ("assist.py", "schema.json", "codex"):
                    copy(root/name,folder)
                (folder/"venv").symlink_to(sys.prefix)
                (folder/"codex").write_text(fake.read_text().replace("Lower vocal and pan left","Keep the vocal centred and move the guitar left.").replace("-2}","-1.5}").replace('"index":0,"field":"pan"','"index":1,"field":"pan"'))
            writes = []
            stop = threading.Event()
            playback = [0]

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
                        elif f=="GetAllTracksInfo": result.update(tracks=[track,dict(track,index=1,name="Guitar L",guid="B")] if fixture else [track])
                        elif f=="GetTrackInfo": result.update(info=track)
                        elif f=="GetProjectName": result.update(name="Test.rpp")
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
                                    env=dict(os.environ,REAPER_BRIDGE_DIR=tmp), capture_output=True,text=True)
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
                response=run(action="preview",prompt="Lower lead vocal and pan left")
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
            finally:
                stop.set()
                thread.join()


if __name__=="__main__":
    unittest.main()
