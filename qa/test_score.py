"""Artificial measurements exercise boundaries. These are never benchmark inputs."""
from copy import deepcopy
from pathlib import Path
import sys
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"bench"))
import score


def fixture(name="D01"):
    rows=[]
    for i,k in enumerate(["1","2","3","4","5","6","warm"]):
        if k=="warm" and name.startswith("T"):
            break
        for j,side in enumerate(("cg","ref")):
            value=90 if side=="cg" else 100
            rows.append(dict(case=name,trial=k,side=side,valid="1",order=str(1+(i+j)%2),
                             returncode="0",elapsed_ms=str(value),cpu_cycles=str(value),
                             peak_working_set_bytes=str(value),peak_commit_bytes=str(value),
                             warm_ns=" ".join([str(value)]*9),loops="1",answer="measured"))
    return rows


class Scores(unittest.TestCase):
    def test_missing_trials_and_timing_only(self):
        rows=fixture()
        self.assertTrue(score.evaluate("D01",rows)["joint"])
        self.assertFalse(score.evaluate("D01",rows[1:])["joint"])
        cold=score.evaluate("D01",rows[:-2])
        self.assertTrue(cold["one"])
        self.assertFalse(cold["joint"])
        t=score.evaluate("T01",fixture("T01"))
        self.assertTrue(t["one"])
        self.assertFalse(t["joint"])
        self.assertFalse(score.evaluate("P01",[])["joint"])

    def test_medians_alone_are_insufficient(self):
        for k in score.METRICS:
            rows=fixture()
            rows[0][k]="100"
            self.assertTrue(score.evaluate("D01",rows)["one"])
            rows[2][k]="100"
            self.assertFalse(score.evaluate("D01",rows)["one"])
        for k in score.METRICS[:2]:
            rows=fixture()
            for i in range(0,12,2):
                rows[i][k]="90.001"
            self.assertFalse(score.evaluate("D01",rows)["joint"])

    def test_nine_blocks(self):
        rows=fixture()
        for n in range(5):
            rows[-2]["warm_ns"]=" ".join(["105"]*n+["90"]*(9-n))
            self.assertEqual(score.evaluate("D01",rows)["joint"],n<=2)
        rows[-1]["warm_ns"]="100 100"
        self.assertFalse(score.evaluate("D01",rows)["joint"])

    def test_no_invalid_trial_can_earn_a_joint_point(self):
        for i in range(14):
            for key,invalid in (("valid","0"),("returncode","2"),("order","0"),("answer","")):
                r=fixture()
                r[i][key]=invalid
                self.assertFalse(score.evaluate("D01",r)["joint"])
        r=fixture()
        self.assertRaises(ValueError,score.evaluate,"D01",r+[deepcopy(r[0])])
        r[0]["elapsed_ms"]="nan"
        self.assertRaises(ValueError,score.evaluate,"D01",r)


if __name__=="__main__":
    unittest.main()
