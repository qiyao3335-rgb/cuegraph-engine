"""Cross-check exact shutter arithmetic by enumerating individual openings."""
from fractions import Fraction as F
import json
from math import ceil, floor
from pathlib import Path
from random import Random
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from engine import run
from sweep import exposure


class Exposure(unittest.TestCase):
    def setUp(self):
        self.job = json.loads((ROOT/"example/shutter.json").read_text(encoding="utf8"))

    def test_shutter_closes_at_impact(self):
        r = run(self.job)
        self.assertTrue(r["ok"],r)
        e = r["clock"]["exposure"]
        self.assertEqual(r["time_exact"],"1/48")
        self.assertEqual(r["clock"]["sample"]["next"],1000)
        self.assertEqual(e["frames"],0)
        self.assertEqual(e["exposed_s"],"0")
        self.assertEqual(e["fraction"],"0")
        self.assertEqual(e["contact_in_window_s"],"1/38400")
        self.assertEqual(e["fit_one_frame_phase_degrees"],"7209/80")
        self.job["clock"]["phase_degrees"] = e["fit_one_frame_phase_degrees"]
        q = run(self.job)
        self.assertEqual(q["time_exact"],r["time_exact"])
        self.assertEqual(q["clock"]["sample"],r["clock"]["sample"])
        self.assertEqual(q["clock"]["frame"]["count_inside"],0)
        self.assertEqual(q["clock"]["exposure"]["frames"],1)
        self.assertEqual(q["clock"]["exposure"]["exposed_s"],"1/38400")
        self.assertEqual(q["clock"]["exposure"]["fraction"],"1")

    def test_zero_duration_and_clipping(self):
        def call(x,y,lo=0,hi=4):
            return exposure(*map(F,(x,y,lo,hi,1,180,0)))
        self.assertEqual(call(1,1)["frames"],1)
        self.assertEqual(call("1/2","1/2")["frames"],0)
        self.assertIsNone(call(1,1)["fraction"])
        self.assertEqual(call(1,4)["frames"],3)
        self.assertEqual(call(1,2)["frames"],2)
        self.assertEqual(call(4,4)["frames"],0)
        self.assertIsNone(call(1,4)["fit_one_frame_phase_degrees"])
        self.assertEqual(call(-1,0)["frames"],1)
        self.assertEqual(call(-3,-1)["contact_in_window_s"],"0")
        self.assertEqual(call(0,"1/2")["fraction"],"1")
        self.assertIsNone(call(0,"1/2")["fit_one_frame_phase_degrees"])

    def test_rate_and_large_range_without_per_frame_iteration(self):
        t = F(10**9)
        r = exposure(-t,t,-t,t,t,F(90),F(10))
        self.assertEqual(r["frames"],2*10**18)
        self.assertEqual(r["fraction"],"1/4")
        self.assertEqual(r["exposed_s"],"500000000")
        self.job["clock"].update(fps="24000/1001",origin="-1001/24000")
        got = run(self.job)["clock"]["exposure"]
        self.assertEqual(got["first"],-1)
        self.assertEqual(got["exposed_s"],"1/48000")
        self.assertEqual(got["fraction"],"4/5")

    def test_invalid_parameters_and_miss(self):
        self.job["v"]=[-1200,0,0]
        self.assertIsNone(run(self.job)["clock"])
        for fields in [dict(phase_degrees=0),dict(shutter_degrees=0),
                       dict(shutter_degrees=361),dict(shutter_degrees=360,phase_degrees=1),
                       dict(shutter_degrees=1,phase_degrees=-2),
                       dict(shutter_degrees=180.5),dict(shutter_degrees=True)]:
            self.job["clock"] = dict(fps=24,hz=48000,**fields)
            self.assertFalse(run(self.job)["ok"])

    def test_periodic_integral_against_individual_frames(self):
        rng = Random(310)
        for _ in range(1500):
            rate = rng.choice([F(1),F(24),F(24000,1001),F(60)])
            a = F(rng.randint(1,16),16)
            p = F(rng.randint(0,int(16*(1-a))),16)
            x = F(rng.randint(-96,96),16)
            y = x + F(rng.randint(0,112),16)
            lo = F(rng.randint(-96,64),16)
            hi = lo + F(rng.randint(1,140),16)
            actual = exposure(x/rate,y/rate,lo/rate,hi/rate,rate,a*360,p*360)
            frames, total = [], F(0)
            for k in range(floor(x)-1,ceil(y)+1):
                begin,end = max(x,lo,k+p),min(y,hi,k+p+a)
                if begin<end or (begin==end and end<hi and end<k+p+a):
                    frames.append(k)
                    total += end-begin
            self.assertEqual(len(frames),actual["frames"])
            self.assertEqual(frames[0] if frames else None,actual["first"])
            self.assertEqual(frames[-1] if frames else None,actual["last"])
            self.assertEqual(F(actual["exposed_s"]),total/rate)
            proposed = actual["fit_one_frame_phase_degrees"]
            earliest_end = max(F(0),y-floor(x)-a)
            max_phase = min(1-a,x-floor(x))
            possible = lo<=x and y<hi and max_phase>=earliest_end and floor(x)+max_phase+a>y
            self.assertEqual(proposed is not None,possible)
            if proposed:
                q = F(proposed)/360
                self.assertTrue(0<=q<=1-a and floor(x)+q<=x<=y<floor(x)+q+a)

    @unittest.skipUnless((ROOT/"bin/cuegraph.pyz").is_file(),"Build the zipapp first")
    def test_examples_work_outside_checkout(self):
        with TemporaryDirectory() as d:
            for name in ("solve","frame","sweep","shutter"):
                result = subprocess.check_output([sys.executable,"-I","-B",ROOT/"bin/cuegraph.pyz",
                                                  "demo",name],cwd=d,timeout=20)
                answer = json.loads(result)
                task = json.loads((ROOT/f"example/{name}.json").read_text(encoding="utf8"))
                self.assertEqual(answer,run(task))
            self.assertFalse(list(Path(d).iterdir()))


if __name__ == "__main__":
    unittest.main()
