"""Guard against false positives across the planning, media and publication paths."""
from pathlib import Path
from tempfile import TemporaryDirectory
import json
import os
import subprocess
import sys
import unittest
import wave

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/"src"))
from engine import run
from timeline import Scene


class Guardrails(unittest.TestCase):
    def setUp(self):
        t=TemporaryDirectory(prefix="cg-safe-")
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.scene={"schema":1,"fps":24,"hz":48000,"window":[0,2],"events":{
            "A":{"kind":"sound","at":0,"length":1},
            "B":{"kind":"sound","at":0,"length":1}}}
        sc=Scene(self.scene)
        edit={"base":sc.revision,"shift":{"A":"1samples"}}
        new,self.plan=sc.apply(edit)
        self.obs=dict(base=sc.revision,revision=new.revision,measured={"A":1})
        (self.root/"cue.srt").write_bytes(b"1\n00:00:01,000 --> 00:00:02,000\nTest\n")
        self.manifest=run({"op":"inventory","files":["cue.srt"]},self.root)["manifest"]
        self.check=dict(op="check",scene=self.scene,edit=edit,evidence=self.obs)
        self.gate={**self.check,"op":"gate","manifest":self.manifest}

    def test_observed_unrequested_change_rejected(self):
        self.assertTrue(run(self.check,self.root)["ok"])
        for name,value in [("B",1),("B",False),("missing",0)]:
            self.obs["measured"]={"A":1,name:value}
            self.assertFalse(run(self.check,self.root)["ok"])
            self.assertFalse(run(self.gate,self.root)["ready"])

    def test_complete_gate_rejects_absence(self):
        missing=run(self.gate,self.root)
        self.assertEqual(missing["issues"][0]["code"],"MISSING_OBSERVATION")
        self.obs["measured"]["B"]=0
        self.assertTrue(run(self.gate,self.root)["ready"])
        self.assertEqual(run(self.check,self.root)["checked"],2)

    def test_explicit_id_disambiguates_label(self):
        self.scene["events"]["B"]["label"]="A"
        bad=run(dict(op="craft",scene=self.scene,move={"A":"1samples"}),self.root)
        self.assertEqual(bad["code"], "AMBIGUOUS_NAME")
        good=run(dict(op="craft",scene=self.scene,move={"id:A":"1samples"}),self.root)
        self.assertEqual(good["moves"][0]["id"],"A")

    def test_invalid_plan_is_not_applied(self):
        q=dict(op="srt",src="cue.srt",out="shift.srt",event="A",
               plan=dict(ok=True,changed=[dict(id="A",delta_s="1/2")]))
        self.assertEqual(run(q,self.root,True)["code"],"PLAN_REVISION")
        self.assertFalse((self.root/"shift.srt").exists())

    def test_growth_limit_precedes_writing(self):
        with wave.open(str(self.root/"in.wav"),"wb") as out:
            out.setparams((1,2,48000,0,"NONE","not compressed"))
            out.writeframes(bytes(16))
        # Exercise the preview only. Never physically emit a large expansion.
        q=dict(op="wav",src="in.wav",mode="resize",shift="64000001samples")
        self.assertEqual(run(q,self.root)["code"],"WAV_GROWTH_LIMIT")

    def test_two_time_pairs_not_silently_accepted(self):
        raw = (b"1\n00:00:01,000 --> 00:00:01,600 00:00:02,000 --> 00:00:02,500\n"
               b"subtitle\n")
        (self.root/"a.srt").write_bytes(raw)
        q=dict(op="srt",src="a.srt",out="b.srt",shift="500ms")
        self.assertEqual(run(q,self.root,True)["code"],"SRT_MULTIPLE_TIMES")
        cli=ROOT/"bin"/"cuegraph-fast.exe"
        if os.name=="nt" and cli.is_file():
            p=subprocess.run([str(cli),"srt","a.srt","b.srt","500"],capture_output=True,
                             cwd=self.root,timeout=10,creationflags=subprocess.CREATE_NO_WINDOW)
            self.assertEqual(p.returncode,2)
            self.assertEqual(json.loads(p.stdout)["code"], "SRT_MULTIPLE_TIMES")
        self.assertFalse((self.root/"b.srt").exists())
        self.assertEqual((self.root/"a.srt").read_bytes(),raw)

    def test_lag_rejects_static_data_disguised_by_shape_or_search_margin(self):
        request=dict(op="lag", reference=[1,[1],1], observed=[1,1,1,2],
                     search=[0,1],expected=0)
        self.assertEqual(run(request)["code"],"STATIC_REFERENCE")
        request.update(reference=[0,1,0],observed=[0,0,0,100])
        self.assertEqual(run(request)["code"],"STATIC_OBSERVATION")

    def test_unsampled_cannot_be_claimed_as_observed(self):
        for kind,at,duration,shift in [("picture","1ms","1ms","1f"),
                                        ("sound","1/1000000","1/1000000","1samples")]:
            scene={**self.scene,"events":{"A":{"kind":kind,"at":at,"length":duration}}}
            sc=Scene(scene)
            edit={"base":sc.revision,"shift":{"A":shift}}
            plan=run(dict(op="plan",scene=scene,edit=edit))
            self.assertTrue(plan["changed"][0]["unsampled"])
            self.assertEqual(plan["frame_ranges"]+plan["sample_ranges"],[])
            claim=dict(base=sc.revision,revision=plan["revision"],measured={"A":1})
            result=run(dict(op="check",scene=scene,edit=edit,evidence=claim))
            self.assertFalse(result["ok"])
            self.assertEqual(result["issues"][0]["code"],"UNSAMPLED_EVENT")
