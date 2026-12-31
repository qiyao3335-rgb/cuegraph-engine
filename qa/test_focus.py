import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from spatial import focus


def flat(*rows):
    return dict(op="layers",viewport=[10,10],layers=list(rows))


def subject(**fields):
    return dict({"id":"word","rect":[2,2,4,4]},**fields)


class FocusTests(unittest.TestCase):
    def test_reasons_and_ties(self):
        q={"op":"batch","jobs":[
            flat(subject(),dict(id="hand",rect=[2,2,4,4])),
            flat(subject(opacity=0.5,mask=[0,0,4,4])),
            flat(subject(rect=[-2,0,4,4])),
            flat(subject()),
            flat(subject()),
            flat(),
            flat(subject(),dict(id="hand",rect=[2,2,3,4])),
        ]}
        ans=focus(q,"word")
        self.assertEqual(ans["best"],{"index":3,"visible_fraction":1.0})
        self.assertEqual(ans["incomplete"],[[0,3],[5,7]])
        self.assertEqual(ans["out_of_frame"],[[2,3]])
        self.assertEqual(ans["masked"],[[1,2]])
        self.assertEqual(ans["faded"],[[1,2]])
        self.assertEqual(ans["missing"],[[5,6]])
        self.assertEqual(ans["occluded_by"],{"hand":[[0,1],[6,7]]})
        self.assertEqual(focus(q,"missing")["missing"],[[0,7]])
        self.assertIsNone(focus(q,"missing")["best"])

    def test_behind_and_hidden(self):
        near={"op":"project","viewport":[20,20],
              "camera":{"eye":[0,0,0],"target":[0,0,-1],"near":1,"far":5,"fov_y":90},
              "objects":[{"id":"word","center":[0,0,1],"size":[1,1]}]}
        res=focus(near,"word")
        self.assertTrue(res["ok"])
        self.assertEqual(res["depth_clipped"],[[0,1]])
        self.assertEqual(res["out_of_frame"],[])
        self.assertIsNone(res["best"])

    def test_refuse_malformed_jobs(self):
        for obj in [None,{},{"op":"batch","jobs":[]},{"op":"batch","jobs":[flat()]*65},
                    {"op":"batch","jobs":[flat(),dict(op="inventory",files=[])]},
                    flat(subject(),subject()),flat(subject(mask=[1]))]:
            self.assertFalse(focus(obj,"word")["ok"])
        for name in ["",None,1,"  ","name\n","a"*129]:
            self.assertFalse(focus(flat(),name)["ok"])
