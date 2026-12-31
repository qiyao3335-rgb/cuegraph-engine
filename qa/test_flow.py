"""Cross-operation regressions. No project files are needed outside this tree."""
from pathlib import Path
import json
import os
import subprocess
import sys
import tempfile
import unittest
from fractions import Fraction as F
from random import Random
from copy import deepcopy

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/'src'))
from timeline import Scene, Failure, verify, read
from advice import advise, lattice
from engine import run
from files import json_value,local
from signals import lag
from placement import run as place

DOC = read(ROOT/'example/scene.json')
EDIT = read(ROOT/'example/edit.json')
OBS = read(ROOT/'example/observed.json')
BIN = ROOT/'bin/cuegraph.pyz'


def basic():
    return {"schema":1,"fps":"30000/1001","hz":48000,"window":[0,10],
            "events":{"cut":{"kind":"event","at":2},
                      "p":{"kind":"picture","parent":"cut","offset":0,"length":"1f"},
                      "q":{"kind":"sound","parent":"cut","offset":"-1/3","length":"1/2"}}}


class Bounds(unittest.TestCase):
    def test_rational_intersection(self):
        self.assertEqual(lattice([F(30000,1001),48000]),F(1001,6000))
        self.assertEqual(lattice([F(30000,1001),48000,1000]),F(1001,1000))
        sc=Scene(basic())
        v=advise(sc,"cut","1f")
        self.assertFalse(v['requested_ok'])
        self.assertEqual(v['choices'][0]['frames'],'5')
        self.assertEqual(v['choices'][0]['samples'],'8008')
        self.assertTrue(advise(sc,'cut','5f')['requested_ok'])
        self.assertFalse(advise(sc,'cut','5f',[1000])['requested_ok'])

    def test_boundaries_vs_exhaustive(self):
        for d,n in [(DOC,"fall"),(DOC,"rings"),(DOC,"wood"),(basic(),"cut")]:
            sc=Scene(d)
            for tick in range(-143,196):
                x=str(tick)+"f"
                a=advise(sc,n,x)
                try:
                    sc.apply({"base":sc.revision,"shift":{n:x}})
                    feasible=True
                except Failure:
                    feasible=False
                self.assertEqual(a['requested_ok'],feasible,(n,x))
                for proposal in a["choices"]:
                    sc.apply({"base":sc.revision,"shift":{n:proposal["seconds"]}})
                    self.assertGreaterEqual(tick*F(proposal['seconds']),0)

    def test_rule_sign(self):
        scene=basic()
        scene["events"]["other"]={"kind":"event","at":"3","locked":True}
        scene["limits"]=[{"left":"cut","right":"other","min":"0.8","max":"1.25"},
                         {"left":"p","right":"q","max":"0.1"}]
        a=advise(Scene(scene),"cut","2f")
        self.assertEqual((a['min_s'],a['max_s']),('-1/4','1/5'))
        self.assertEqual(a["legal_moves"],2)

    def test_empty_or_one_direction(self):
        no=advise(Scene(DOC),'fall','-1f')
        self.assertTrue(no["no_move_in_requested_direction"])
        self.assertEqual(no["choices"],[])
        s=basic()
        s["window"]=["1.65","2.2"]
        s["events"]["q"]["length"]="1/3"
        a=advise(Scene(s),'cut','5f')
        self.assertEqual(a["legal_moves"],0)
        self.assertFalse(a["requested_ok"])

    def test_upper_open_for_anchor(self):
        s=basic()
        s["events"]={"cut":{"kind":"event","at":2}}
        a=advise(Scene(s),'cut','8s')
        self.assertFalse(a["max_inclusive"])
        self.assertFalse(a["requested_ok"])
        self.assertIsNone(a["step_s"])

    def test_mix_tail_in_bounds(self):
        s=basic()
        s['mix_tail']='2.00001'
        a=advise(Scene(s),'cut','7')
        self.assertEqual(a["upper_cause"],['mix_tail','q'])
        self.assertFalse(a["requested_ok"])

    def test_no_evidence_vacuous_pass(self):
        s=basic()
        s["events"]={"x":{"kind":"event","at":2}}
        sc=Scene(s)
        n,p=sc.apply({"base":sc.revision,"shift":{"x":"1f"}})
        with self.assertRaisesRegex(Failure,"NO_OBSERVABLE_CHANGE"):
            verify(p,{"base":sc.revision,"revision":n.revision,"measured":{}})

    def test_strict_scalars(self):
        for field,bad in [("schema",True),("window","13"),("limits",{}),("title",[])]:
            with self.assertRaises(Failure):
                Scene({**DOC,field:bad})
        with self.assertRaisesRegex(Failure,"NONFINITE_JSON"):
            json_value('{"n":1e999}')
        with self.assertRaisesRegex(Failure,"DUPLICATE_KEY"):
            json_value('{"op":"plan","op":"commit"}')

    def test_unrelated_branches(self):
        sc=Scene(DOC)
        new,p=sc.apply({"base":sc.revision,"shift":{"trunk":"1f","sweep":"100ms"}})
        ref=Scene(new.doc)
        self.assertEqual((ref.at,ref.end,ref.revision),(new.at,new.end,new.revision))
        self.assertEqual([e['ticks'] for e in p['changed']],[1,4800])
        new.doc["events"]["wood"]["label"]="changed"
        new.doc["limits"][0]["min"]="0"
        new.doc["window"][1]=1
        self.assertEqual(sc.doc,DOC)

    def test_random_sparse_differential(self):
        rng=Random(2049)
        sc=Scene(DOC)
        for i in range(180):
            n=rng.choice(["leaves","rings","trunk","fall","touch","wood","wash","thud"])
            value=f"{rng.choice([-2,-1,1,2])}f"
            raw=deepcopy(sc.doc)
            row=raw["events"][n]
            row["offset"]=str(sc.time(row["offset"])+sc.time(value))
            patch={"base":sc.revision,"shift":{n:value}}
            try:
                gold=Scene(raw)
            except Failure as exc:
                with self.assertRaises(Failure) as ctx:
                    sc.apply(patch)
                self.assertEqual(exc.record["code"],ctx.exception.record["code"])
                continue
            nxt,plan=sc.apply(patch)
            self.assertEqual((gold.doc,gold.at,gold.end,gold.revision),
                             (nxt.doc,nxt.at,nxt.end,nxt.revision))
            self.assertEqual({r["id"] for r in plan["changed"]},
                             {k for k in sc.at if sc.at[k]!=gold.at[k]})
            sc=nxt


class Flow(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory(prefix='cg-check-')
        self.addCleanup(t.cleanup)
        self.base=Path(t.name)

    def ask(self,job,write=False):
        return run(job,self.base,write)

    def command(self,*args,data=None):
        p=subprocess.run([sys.executable,"-I","-B",str(BIN),*args],input=data,
                         cwd=self.base,capture_output=True,timeout=15)
        self.assertEqual(p.stderr,b"")
        return p.returncode,[json.loads(line) for line in p.stdout.splitlines()]

    def test_new_file_and_stale_base(self):
        job={"op":"craft","scene":"@example","move":{"reflection starts":"12f"},
             "keep":["caption","axe"],"out":"new.json"}
        self.assertEqual(self.ask(job)['code'],'WRITE_DISABLED')
        self.assertEqual(self.ask(job,True)['code'],'EXPLICIT_BASE_REQUIRED')
        job["base"]="old"
        self.assertEqual(self.ask(job,True)['code'],'STALE_REVISION')
        job["base"]=EDIT["base"]
        job["evidence"]={**OBS,"measured":{**OBS['measured'],"wash":0}}
        self.assertEqual(self.ask(job,True)['code'],'EVIDENCE_MISMATCH')
        self.assertFalse((self.base/"new.json").exists())
        job["evidence"]="@example"
        self.assertTrue(self.ask(job,True)['ok'])
        self.assertEqual(Scene(read(self.base/"new.json")).revision,OBS["revision"])
        self.assertEqual(self.ask(job,True)['code'],'OUTPUT_EXISTS')
        self.assertEqual(len(list(self.base.iterdir())),1)

    def test_ambiguous_protected_and_typo(self):
        job={"op":"craft","scene":DOC,"move":{"a":"12f"}}
        self.assertEqual(self.ask(job)['code'],'AMBIGUOUS_NAME')
        job["move"]={"fall":"12f"}
        self.assertEqual(self.ask({**job,'keep':['trunk']})['code'],'KEEP_VIOLATION')
        self.assertEqual(self.ask({**job,'kep':['trunk']})['code'],'JOB_FIELDS')
        self.assertEqual(self.ask({**job,'move':{'fall':'12f','Reflection starts':'1f'}})['code'],
                         'DUPLICATE_MOVE')

    def test_batch_preview_only(self):
        jobs=[{"op":"query","scene":DOC,"id":"axe"},
              {"op":"commit","scene":DOC,"edit":EDIT,"out":"new.json"}]
        z=self.ask({"op":"batch","jobs":jobs},True)
        self.assertFalse(z["ok"])
        self.assertEqual(z["results"][1]["code"],"WRITE_DISABLED")
        self.assertFalse((self.base/"new.json").exists())

    def test_gate(self):
        a=self.base/'a.wav';a.write_bytes(b"asset")
        p=self.ask(dict(op='inventory',files=['a.wav']))
        gate=dict(op='gate',manifest=p['manifest'],scene=DOC,edit=EDIT,evidence=OBS)
        self.assertTrue(self.ask(gate)['ready'])
        a.write_bytes(b'other')
        rejected=self.ask(gate)
        self.assertFalse(rejected['ready'])
        self.assertEqual(rejected['issues'][0]['code'],'CONTENT_CHANGED')
        a.unlink()
        self.assertEqual(self.ask(gate)['issues'][0]['code'],'INPUT_MISSING')

    def test_outside_workspace(self):
        for name in ["../nope","//host/f","/etc/passwd",r"C:\outside","a/./b",
                     "con.txt","a/.","b:ads","secret\0","..\\x","a/../b","./a","a \\b"]:
            with self.assertRaises(Failure,msg=name):
                local(self.base,name)
        q=dict(op="history.create",path="../bad.cgh",scene=DOC)
        self.assertEqual(self.ask(q,True)['code'],'LOCAL_PATH')

    def test_direct_srt_binding(self):
        f=self.base/'a.srt'
        f.write_bytes(b"1\r\n00:00:02,000 --> 00:00:03,000\r\nabc\r\n")
        job=dict(op='srt',src='a.srt',scene=DOC,edit=EDIT,event='trunk')
        self.assertEqual(self.ask(job)['ticks'],500)
        job['out']='later.srt'
        self.assertEqual(self.ask(job)['code'],'WRITE_DISABLED')
        self.assertTrue(self.ask(job,True)['verified'])
        self.assertEqual((self.base/'later.srt').read_bytes(),f.read_bytes().replace(b',000',b',500'))
        self.assertEqual(self.ask({**job,"event":"caption","out":"locked.srt"},True)["code"],"PLAN_EVENT")
        self.assertFalse((self.base/"locked.srt").exists())

    def test_zipapp_cli_and_stream(self):
        rc,rows=self.command('demo')
        self.assertEqual((rc,rows[0]['observations']),(0,12))
        rc,rows=self.command('craft','@example','fall','-1f','--keep','bank')
        self.assertEqual((rc,rows[0]['code']),(2,'CONFLICT'))
        raw=b'{"op":"query","scene":"@example","id":"rings"}\n{"op":"unknown"}\n'
        rc,rows=self.command('stream',data=raw)
        self.assertEqual(rc,2)
        self.assertEqual(rows[0]['event']['path'],['axe','fall','touch','rings'])
        self.assertEqual(rows[1]['code'],'UNKNOWN_OP')
        self.assertFalse(list(self.base.iterdir()))

    def test_store(self):
        job={"op":"history.create","path":"take.cgh","scene":"@example"}
        r=self.ask(job,True)
        self.assertTrue(r['ok'])
        q={"op":"history.append","path":"take.cgh","base_seq":0,"base":r["revision"],"shift":EDIT["shift"]}
        a=self.ask(q,True)
        self.assertEqual(a['revision'],OBS['revision'])
        self.assertEqual(self.ask(q,True)['code'],'STALE_REVISION')
        self.assertEqual(self.ask(dict(op='history.get',path='take.cgh',seq=0))['scene'],DOC)

    def test_malformed_observations(self):
        for bad in [None,[],{"revision":OBS["revision"],"base":OBS["base"],"measured":True}]:
            r=self.ask(dict(op='check',scene=DOC,edit=EDIT,evidence=bad))
            self.assertFalse(r["ok"])
        self.assertFalse(self.ask(dict(op="motion"))["ok"])


class Measurement(unittest.TestCase):
    def test_static_and_alias(self):
        with self.assertRaisesRegex(Failure,"STATIC_REFERENCE"):
            lag([0]*8,[1]*8,[-2,2])
        result=lag([0,1]*10,[0,1]*10,[-2,2])
        self.assertFalse(result['ok'])
        self.assertEqual(result['code'],"AMBIGUOUS_LAG")

    def test_signed_motion(self):
        values=[x*x%103 for x in range(120)]
        for k in [-3,0,4]:
            b=[values[max(0,min(len(values)-1,i-k))] for i in range(len(values))]
            self.assertEqual(lag(values,b,[-4,4])['measured_ticks'],k)
            self.assertEqual(lag(values,b,[-4,4],expected=k+1)['code'],"WRONG_DELAY")
            b[20]+=50
            self.assertEqual(lag(values,b,[-4,4],max_mae=0.01)['code'],"SIGNAL_MISMATCH")

    def test_bad_signal(self):
        for a,b in [([1,2,3],[]),([True]*10,[1]*10),([1,float('inf'),2],[1,2,3])]:
            with self.assertRaises(Failure):
                lag(a,b,[-1,1])


if __name__ == "__main__":
    unittest.main()
