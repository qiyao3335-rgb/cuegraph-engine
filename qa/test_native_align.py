"""PCM checks with independent integer correlation and actual worker invocations."""
from array import array
import json
import os
from pathlib import Path
from random import Random
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT/"bench"),str(ROOT/"src")]
from check_align import direct
from alignment_cases import cases,fixture
from engine import run

BIN=ROOT/"bin/cuegraph-align.exe"


@unittest.skipUnless(os.name=="nt" and BIN.is_file(),"Optional Windows PCM worker")
class NativeAlignment(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)

    def call(self,x,y,lag,low=.55,margin=.1,warm=False,good=True):
        args=[BIN,"a.pcm","b.pcm","48000",str(lag),str(low),str(margin)]
        if warm:
            args.append("--warm")
        raw=[b if isinstance(b,bytes) else array("h",b).tobytes() for b in (x,y)]
        for path,data in zip(args[1:3],raw):
            (self.folder/path).write_bytes(data)
        p=subprocess.run(args,cwd=self.folder,capture_output=True,
                         creationflags=subprocess.CREATE_NO_WINDOW,timeout=30)
        self.assertEqual(p.returncode,0 if good else 2,(p.stdout,p.stderr))
        r=json.loads(p.stdout)
        for path,data in zip(args[1:3],raw):
            self.assertEqual((self.folder/path).read_bytes(),data)
        self.assertEqual(len(list(self.folder.iterdir())),2)
        return r

    def compare(self,x,y,limit):
        expected=direct(x,y,limit)
        result=self.call(x,y,limit)
        self.assertEqual((result["ok"],result["lag_samples"]),
                         (expected["ok"],expected["lag_samples"]))
        for name in ("score","margin"):
            self.assertAlmostEqual(result[name],expected[name],places=11)
        portable=run(dict(op="align",reference="a.pcm",observed="b.pcm",
                          max_lag=limit,rate=48000),self.folder)
        for name in ("ok","lag_samples","polarity","shift_observed_samples","code"):
            self.assertEqual(result.get(name),portable.get(name))
        return result

    def test_both_kernels_against_direct_correlation(self):
        rng=Random(3101)
        for n,limit in [(12,0),(300,5),(512,108),(513,108),(1025,120),(4093,270)]:
            for lo,hi in [(-32768,32767),(32763,32767)]:
                x=[rng.randint(lo,hi) for _ in range(n)]
                shift=limit//2
                y=[rng.randint(lo,hi) for _ in range(shift)]+x[:n-shift]
                self.assertEqual(self.compare(x,y,limit)["lag_samples"],shift)
        x=[32767 if i%2 else -32768 for i in range(1503)]
        self.assertEqual(self.compare(x,x[::-1],80)["code"],"AMBIGUOUS_LAG")

    def test_invalid_or_unsynchronized_input(self):
        x=[1,2,0,0,0]
        for bad in [1.1,"NaN","Inf","1e","-0.01"]:
            self.assertFalse(self.call(x,x,1,bad,good=False)["ok"])
        for y,lag in [(b"",0),(b"\x01\x02\x03",1),(x[:-1],1),(x,-1),(x,2)]:
            self.assertFalse(self.call(x,y,lag,good=False)["ok"])
        self.assertEqual(self.call(x,[6]*len(x),1)["code"],"NO_VARIATION")
        self.assertEqual(self.call([0,1,0,-1],[1,0,-1,0],0,0,0)["code"],"WEAK_MATCH")

    def test_short_wrap_edges_and_fallback(self):
        rng=Random(231118)
        # With a 1024-bin lower power of two, the work cap permits d <= 90.
        for extra in (1,2,27,89,90,91,201):
            limit=100
            x=[rng.randint(-32768,32767) for _ in range(1024+extra)]
            for lag in (limit,max(1,limit-extra+1)):
                y=[2222]*lag+x[:-lag]
                self.assertEqual(self.compare(x,y,limit)["lag_samples"],lag)

    def test_polarity_and_ambiguity(self):
        for i in (0,5,10,15,16,17):
            t=cases()[i]["task"]
            x,y,expected=fixture(t)
            r=self.call(x,y,t["max_lag"])
            self.assertEqual(r["lag_samples"],expected["lag_samples"])
            if i==5:
                self.assertEqual(r["polarity"],-1)
                self.assertEqual(r["shift_observed_samples"],-638)
            if not r["ok"]:
                self.assertNotIn("shift_observed_samples",r)

    def test_same_answer_with_timing(self):
        t=cases()[8]["task"]
        x,y,_=fixture(t)
        cold=self.call(x,y,t["max_lag"])
        hot=self.call(x,y,t["max_lag"],warm=True)
        self.assertGreater(hot.pop("loops"),0)
        self.assertEqual(len(hot.pop("warm_ns")),9)
        self.assertEqual(hot,cold)

    def test_thresholds_and_opposite_sign_tie(self):
        x=[1]+[-1]*20+[1]*20+[-1]
        r=self.call(x,x,1)
        self.assertEqual(r["lag_samples"],0,r)
        self.assertAlmostEqual(r["margin"],0.1)
        self.assertFalse(self.call(x,x,1,margin=.1000001)["ok"])
        r=self.call([0,0,1,1,0],[0,1,1,0,0],1,margin=0)
        self.assertEqual(r.get("code"),"AMBIGUOUS_LAG",r)
        self.assertIsNone(r["lag_samples"])
        for sign in (1,-1):
            x=[0]+[sign]*4092
            y=[sign]+[0]*4092
            r=self.call(x,y,0,low=1)
            self.assertEqual(r.get("polarity"),-1,r)
        x=[1]*20+[0]*10
        y=[1]*17+[0]*10+[1]*3
        self.assertEqual(self.call(x,y,0)["lag_samples"],0)
        self.assertEqual(self.call(x,y,0,low=.5500001)["code"],"WEAK_MATCH")
        x=[32000,-32000]*32769
        y=x.copy()
        y[0]-=1
        y[-1]+=1
        self.assertEqual(self.call(x,y,1,margin=0)["code"],"AMBIGUOUS_LAG")


if __name__=="__main__":
    unittest.main()
