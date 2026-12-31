"""Sweep integration, exact timing and native equivalence checks."""
import json
from math import isclose
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"src"),str(ROOT/"bench")]
from engine import run
from collision_cases import cases
from check_sweep import check

BIN=ROOT/"bin/cuegraph-space.exe"
D={r["id"]:r["task"] for r in cases()}


class Timing(unittest.TestCase):
    def test_missed_between_samples(self):
        hit=run(dict(D["D01"],clock=dict(fps=24,hz=48000),explain=True))
        self.assertEqual(hit["contact_duration_s"],"1/38400")
        self.assertEqual(hit["clock"]["frame"]["count_inside"],0)
        self.assertEqual(hit["clock"]["frame"]["delay_s"],"1/48")
        self.assertEqual(hit["clock"]["sample"]["first_inside"],1000)
        self.assertEqual(hit["clock"]["sample"]["count_inside"],2)
        self.assertEqual(hit["normal"],[-1,0,0])

    def test_closed_contact_half_open_window(self):
        for k,seen,where,follow,delay in [
            ("D06",False,30,30,"0"),("D07",True,0,0,"0"),
            ("D08",True,24,24,"0"),("D17",True,48,48,"0"),("D20",True,26,27,"1/72")]:
            out=run(dict(D[k],clock=dict(fps=24,hz=48000)))
            self.assertIsNotNone(out["collider"])
            frame=out["clock"]["frame"]
            self.assertEqual((frame["count_inside"]>0,frame["containing"],
                              frame["next"],frame["delay_s"]),(seen,where,follow,delay))
        cut=run(dict(D["D06"],clock=dict(fps=24,hz=48000)))
        self.assertFalse(cut["clock"]["in_window"])
        self.assertFalse(cut["clock"]["sample"]["next_in_window"])
        extended=run(dict(D["D06"],clock=dict(fps=24,hz=48000,origin="1/4",window=[0,2])))
        self.assertEqual(extended["clock"]["frame"]["first_inside"],36)

    def test_ntsc_and_fractional_audio(self):
        clock=dict(fps="30000/1001",hz=48000)
        d8=run(dict(D["D08"],clock=clock,explain=True))
        self.assertTrue(d8["instant"])
        self.assertIsNone(d8["clock"]["frame"]["first_inside"])
        self.assertIsNone(d8["normal"])
        d20=run(dict(D["D20"],clock=clock))
        self.assertEqual(d20["clock"]["frame"]["next"],34)
        self.assertEqual(d20["clock"]["sample"]["next"],53334)
        self.assertEqual(d20["clock"]["sample"]["delay_s"],"1/72000")

    def test_nearest_gap_away_from_any_face_crossing(self):
        task=dict(op="sweep",p=[0,0,0],v=[1,1,0],duration=10,
                  boxes=[dict(id="needle",min=[2,4,1],max=[2,4,1])],explain=True)
        n=run(task)["nearest"]
        self.assertEqual(n["time_exact"],"3")
        self.assertEqual(n["distance_squared_exact"],"3")
        self.assertEqual(n["separation"],[1,-1,-1])
        task.update(duration=0)
        self.assertEqual(run(task)["nearest"]["distance_squared_exact"],"21")
        task.update(half=[1,1,1],duration=3)
        self.assertEqual(run(task)["time_exact"],"3")

    def test_reject_invalid_clock_and_inputs(self):
        for cfg in [False,{},dict(fps=True,hz=44100),dict(fps="24",hz=0),
                    dict(fps=24,hz=48000,window=[1,1]),dict(fps=24,hz=48000,first=0)]:
            self.assertFalse(run(dict(D["D18"],clock=cfg))["ok"])
        for bad in [float("inf"),float("nan"),True,"1/0",10**9+1]:
            self.assertFalse(run(dict(D["D01"],duration=bad))["ok"])
        self.assertTrue(run(dict(D["D01"],duration="1/48"))["ok"])

    def test_packed_read_only(self):
        task={"op":"batch","jobs":[D["D03"],dict(D["D16"],explain=True)]}
        p=subprocess.run([sys.executable,"-I","-B",ROOT/"bin/cuegraph.pyz","run","-"],
                         input=json.dumps(task).encode(),capture_output=True,check=True,timeout=10)
        self.assertEqual(json.loads(p.stdout),run(task))


@unittest.skipUnless(os.name=="nt" and BIN.is_file(),"Optional Windows spatial worker")
class Native(unittest.TestCase):
    def call(self,task,good=True,extra=()):
        raw=task if isinstance(task,bytes) else json.dumps(task,ensure_ascii=False).encode()
        p=subprocess.run([BIN,"-",*extra],input=raw,timeout=10,capture_output=True,
                         creationflags=subprocess.CREATE_NO_WINDOW)
        self.assertEqual(p.returncode,0 if good else 2,(p.stdout,p.stderr))
        r=json.loads(p.stdout)
        self.assertIs(r["ok"],good)
        return r

    def compare(self,task):
        a=run(task)
        b=self.call(task)
        self.assertTrue(a["ok"])
        for k in ("collider","time_exact","exit_exact","position","initial","normal","faces",
                  "time","exit_time"):
            if k=="position" and a[k] is not None:
                for x,y in zip(a[k],b[k],strict=True):
                    self.assertTrue(isclose(x,y,rel_tol=1e-14,abs_tol=1e-14),(task,a,b))
            elif k in ("time","exit_time") and a[k] is not None:
                self.assertTrue(isclose(a[k],b[k],rel_tol=1e-14))
            else:
                self.assertEqual(a[k],b[k],(k,task,a,b))
        return b

    def test_all_sealed_cases(self):
        for name,t in D.items():
            with self.subTest(case=name):
                self.assertTrue(check(t,self.compare(t)))

    def test_cancellation_and_order_below_double_resolution(self):
        t=dict(op="sweep",p=[-10**9,0,0],v=[10**9,0,0],duration=2,
               boxes=[dict(id="thin",min=[1e-9,0,0],max=[3e-9,0,0])])
        r=self.compare(t)
        self.assertEqual(r["position"][0],1e-9)
        self.assertEqual(r["time_exact"],"1000000000000000001/1000000000000000000")
        t.update(p=[0,0,0],v=[999999999,0,0],boxes=[
            dict(id="far",min=[10**9,0,0],max=[10**9,0,0],v=[2e-9,0,0]),
            dict(id="near",min=[10**9,0,0],max=[10**9,0,0],v=[1e-9,0,0])])
        self.assertEqual(self.compare(t)["collider"],"near")

    def test_unicode_and_extents(self):
        label='A "窗" \\ 🚢'
        t=dict(op="sweep",p=[7,0,0],v=[-2,0,0],half=[1,2,0],duration=3,
               boxes=[dict(id=label,min=[1,0,0],max=[2,1,0],v=[1,0,0])])
        a=self.compare(t)
        self.assertEqual(a["time_exact"],"4/3")
        self.assertEqual(a["faces"],["+x","-z","+z"])
        self.assertEqual(a,self.call(b"\xef\xbb\xbf"+json.dumps(t).encode()))

    def test_native_guardrails(self):
        for bad in [dict(D["D02"],boxes=[]),dict(D["D01"],p=[False,0,0]),
                    dict(D["D01"],half=[0,-1,0]),dict(D["D03"],duration=1.0000000001),
                    dict(D["D02"],boxes=D["D02"]["boxes"]*2),dict(D["D01"],clock={}),
                    b'{"op":"sweep","op":"sweep"}',b'{"op":"sweep"} {}',b'\xff']:
            self.call(bad,False)
        with TemporaryDirectory() as d:
            path=Path(d)/"测试.json"
            path.write_bytes(json.dumps(D["D01"]).encode())
            ok=subprocess.run([BIN,path.name],cwd=d,capture_output=True,timeout=10)
            self.assertEqual(json.loads(ok.stdout)["time_exact"],"1/48")
            for s in [path,"../file.json","AUX.json"]:
                self.assertEqual(subprocess.run([BIN,s],cwd=d,capture_output=True,
                                                 timeout=10).returncode,2)

    def test_optional_timing_does_not_change_answer(self):
        r=self.call(D["D20"],extra=["--warm"])
        self.assertGreater(r.pop("loops"),0)
        samples=r.pop("warm_ns")
        self.assertEqual(len(samples),9)
        self.assertGreater(min(samples),0)
        self.assertEqual(r,self.call(D["D20"]))


if __name__=="__main__":
    unittest.main()
