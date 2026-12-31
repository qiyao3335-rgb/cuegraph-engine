"""Native framing and full-shot equivalence. External camera hosts are optional."""
from copy import deepcopy
import json
from math import isclose
import os
from pathlib import Path
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"src"),str(ROOT/"bench"),str(ROOT/"qa")]
from engine import run
from camera_cases import cases
from check_frame import check
from test_frame_motion import _examples

EXE=ROOT/"bin/cuegraph-space.exe"


@unittest.skipUnless(os.name=="nt" and EXE.is_file(),"Optional Windows spatial worker")
class NativeFrame(unittest.TestCase):
    def native(self,task,good=True,warm=False):
        command=[EXE,"-"]+(["--warm"] if warm else [])
        raw=task if isinstance(task,bytes) else json.dumps(task,ensure_ascii=False).encode()
        p=subprocess.run(command,input=raw,capture_output=True,timeout=15,
                         creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(p.returncode,0 if good else 2,(p.stdout,p.stderr))
        out=json.loads(p.stdout)
        self.assertIs(out["ok"],good)
        return out

    def compare(self,t):
        a=run(t)
        b=self.native(t)
        self.assertTrue(a["ok"])
        self.assertEqual(set(a),set(b))
        for k in ("distance","max_distance","minimum_needed","maximum_allowed"):
            if a.get(k) is None:
                self.assertIsNone(b.get(k))
            else:
                self.assertTrue(isclose(a[k],b[k],rel_tol=1e-11,abs_tol=1e-11),(t,a,b))
        self.assertEqual(a.get("reason"),b.get("reason"))
        for key in ("limiting","blocking"):
            if a[key] is None:
                self.assertIsNone(b[key])
            else:
                self.assertEqual((a[key]["id"],a[key]["edge"]),(b[key]["id"],b[key]["edge"]))
                self.assertAlmostEqual(a[key]["t"],b[key]["t"],places=10)
        if a["eye"] is None:
            self.assertIsNone(b["eye"])
        else:
            for x,y in zip(a["eye"],b["eye"],strict=True):
                self.assertTrue(isclose(x,y,rel_tol=1e-10,abs_tol=1e-10))
        return b

    def test_static(self):
        for row in cases():
            with self.subTest(case=row["id"]):
                t=row["task"]
                self.assertTrue(check(t,self.compare(t)))

    def test_motion(self):
        for name,t,_,_ in _examples():
            with self.subTest(name=name):
                self.compare(t)

    def test_problem_fields(self):
        t=cases()[0]["task"]
        cam=t["camera"]
        invalid=[
            (dict(t,insets=[960,0,960,0]),"FRAME_INSETS","insets"),
            (dict(t,viewport=[1,0]),"SPATIAL_VIEWPORT","viewport"),
            (dict(t,camera=dict(cam,target=cam["eye"])),"SPATIAL_BASIS","camera"),
            (dict(t,points=[dict(id=17,xyz=[0,0,0])]),"SPATIAL_ID","id"),
            (dict(t,points=[dict(id="p",xyz=[0,0])]),"SPATIAL_VECTOR","points.xyz"),
            (dict(t,points=[dict(id="p",xyz=[0,0,False])]),"SPATIAL_NUMBER","points.xyz"),
            (dict(t,points=[dict(id="p",xyz=[0,0,1],v=[0,0,0])]),"MOTION_DURATION","duration")]
        for job,code,field in invalid:
            r=self.native(job,False)
            self.assertEqual((r["code"],r["field"]),(code,field))
            self.assertEqual(run(job)["code"],code)
        box=dict(id="q",min=[1,1,1],max=[2,2,2])
        for mixed in ({"boxes":[box],**t},dict(t,boxes=[box])):
            self.native(mixed,False)
        self.native(b'{"op":"frame","op":"frame"}',False)

    def test_warm_and_unicode(self):
        t=deepcopy(cases()[-1]["task"])
        t["points"][0]["id"]='尖端 "亮" 🚀'
        base=self.compare(t)
        timed=self.native(t,warm=True)
        self.assertGreater(timed.pop("loops"),0)
        self.assertEqual(len(timed.pop("warm_ns")),9)
        self.assertEqual(base,timed)

    def test_compiled_sample(self):
        t=json.loads((ROOT/"example/frame.json").read_text("utf-8"))
        cmd=[sys.executable,"-I","-B",ROOT/"bin/cuegraph.pyz","run","example/frame.json"]
        self.assertEqual(json.loads(subprocess.check_output(cmd,cwd=ROOT,timeout=10)),run(t))
        self.compare(t)


if __name__=="__main__":
    unittest.main()
