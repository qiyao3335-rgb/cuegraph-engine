"""Independent exhaustive scene checks and algebraic edge cases."""
from copy import deepcopy
from fractions import Fraction as F
from math import ceil
from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import json
import subprocess
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"src"))
from duet import search
from engine import run
from timeline import read,Scene,Failure

SAMPLE=read(ROOT/"example/scene.json")
JOB=read(ROOT/"example/solve.json")


def materialize(base, step, actions, keep=()):
    """Slow oracle. Edit actual terms and re-parse every time and constraint."""
    doc=deepcopy(base.doc)
    for name,value in actions.items():
        e=doc["events"][name]
        field="offset" if "parent" in e else "at"
        e[field]=str(base.time(e[field])+step*value)
    other=Scene(doc)
    for name,entry in base.events.items():
        delta=other.at[name]-base.at[name]
        if not delta:
            continue
        if entry.get("locked") or name in keep:
            raise Failure("PROTECTED",id=name)
        if entry["kind"] in ("picture","sound"):
            sound=entry["kind"]=="sound"
            rate=base.hz if sound else base.fps
            if (delta*rate).denominator!=1:
                raise Failure("OFF_GRID",id=name)
            if ceil(base.at[name]*rate)==ceil(base.end[name]*rate):
                raise Failure("INVISIBLE",id=name)
            if sound and (ceil(max(base.end[name],other.end[name])*rate)
                          +ceil(base.tail*rate)>ceil(base.hi*rate)):
                raise Failure("TAIL",id=name)
    return other


class Duet(unittest.TestCase):
    def test_all_949_scenes(self):
        base=Scene(SAMPLE)
        good,failed=0,{}
        for x in range(-12,61):
            for y in range(-6,7):
                try:
                    materialize(base,F(1,24),dict(fall=x,touch=y))
                    good+=1
                except Failure as exc:
                    r=exc.record
                    reason=r["code"]+"/"+r.get("id","")
                    failed[reason]=failed.get(reason,0)+1
        self.assertEqual(good,572)
        self.assertEqual(good+sum(failed.values()),949)
        self.assertEqual(run(JOB)["feasible"],good)

    def test_local_and_world(self):
        r=run(dict(JOB,ledger=True))
        self.assertTrue(r["ok"])
        self.assertEqual(r["combinations"],949)
        self.assertEqual(r["local_steps"],dict(fall=12,touch=-4))
        self.assertEqual(r["world_steps"],dict(fall=12,touch=8))
        self.assertEqual(r["world_bounds"]["touch"]["upper_cause"],["window","rings"])
        moved={row["id"]:row["ticks"] for row in r["plan"]["changed"] if "ticks" in row}
        self.assertEqual(moved,dict(trunk=12,leaves=12,wood=24000,sweep=24000,
                                   shock=8,rings=8,thud=16000,wash=16000))
        obs=dict(revision=r["revision"],base=r["base"],measured=moved)
        moved.update(dict.fromkeys(JOB["keep"],0))
        self.assertTrue(run(dict(JOB,evidence=obs))["ok"])
        moved["wash"]=24000
        self.assertEqual(run(dict(JOB,evidence=obs))["code"],"EVIDENCE_MISMATCH")
        self.assertEqual(run(dict(JOB,axes=JOB["axes"][::-1]))["revision"],r["revision"])

    def test_both_old_and_new_operations(self):
        edit=dict(base=Scene(SAMPLE).revision,shift={"fall":"12f","touch":"-4f"})
        self.assertEqual(run(dict(op="plan",scene="@example",edit=edit))["code"],
                         "AMBIGUOUS_MOVE")
        self.assertEqual(run(dict(JOB,axes=[JOB["axes"][0]]*2))["code"],"DUPLICATE_MOVE")
        self.assertEqual(run(dict(JOB,keep="axe"))["code"],"SOLVE_FIELDS")
        self.assertEqual(run(dict(JOB,step="0f"))["code"],"STEP")
        self.assertEqual(run(dict(JOB,axes=[JOB["axes"][0],{}]))["code"],"AXIS")
        for invalid in (True,0.0,10**9+1,"1"):
            axes=deepcopy(JOB["axes"])
            axes[1]["prefer"]=invalid
            self.assertEqual(run(dict(JOB,axes=axes))["code"],"AXIS")
        axes=deepcopy(JOB["axes"])
        axes[1]["id"]="axe"
        self.assertEqual(run(dict(JOB,axes=axes))["code"],"LOCKED")

    def test_saves_only_with_base_and_explicit_opt_in(self):
        base=Scene(SAMPLE)
        job=dict(JOB,out="result.json")
        with TemporaryDirectory() as temp:
            dest=Path(temp)/"result.json"
            self.assertEqual(run(job,temp)["code"],"WRITE_DISABLED")
            self.assertEqual(run(job,temp,True)["code"],"EXPLICIT_BASE_REQUIRED")
            self.assertEqual(run(dict(job,base="bad"),temp,True)["code"],"STALE_REVISION")
            self.assertFalse(dest.exists())
            job["base"]=base.revision
            r=run(job,temp,True)
            self.assertTrue(r["scene_written"])
            self.assertEqual(Scene(read(dest)).revision,r["revision"])
            self.assertEqual(run(job,temp,True)["code"],"OUTPUT_EXISTS")
            self.assertEqual(r["revision"],materialize(base,F(1,24),dict(fall=12,touch=-4)).revision)

    def test_cancel_inherited_shift_to_hold_world_clock(self):
        r=run(dict(JOB,keep=["wash"]))
        self.assertEqual(r["world_steps"]["touch"],0)
        self.assertEqual(r["local_steps"],dict(fall=6,touch=-6))
        self.assertEqual(r["feasible"],7)
        self.assertFalse(r["preferred_ok"])
        self.assertEqual(r["changed"],5)
        doc=deepcopy(SAMPLE)
        doc["events"]["wash"]["locked"]=True
        self.assertEqual(run(dict(JOB,scene=doc))["world_steps"],r["world_steps"])

    def test_do_not_silently_protect_the_wrong_clock(self):
        doc=deepcopy(SAMPLE)
        doc["events"]["id:fall"]=dict(kind="event",at=131)
        self.assertEqual(run(dict(JOB,scene=doc,keep=["id:fall"]))["code"],"AMBIGUOUS_NAME")

    def test_tiny_steps_survive_round_trip_and_inherited_clock_is_attributed(self):
        doc=dict(schema=1,fps=1,hz=1,window=[0,4],events=dict(
            x=dict(kind="event",at=1),y=dict(kind="event",parent="x",offset=0)))
        axes=[dict(id="x",min=0,max=1,prefer=1),dict(id="y",min=0,max=0,prefer=0)]
        job=dict(op="solve",scene=doc,step="0.00000000000000000000001",axes=axes,ledger=True)
        r=run(job)
        self.assertEqual(r["feasible"],2)
        for row in r["plan"]["changed"]:
            self.assertEqual(row["cause"],"x")
            self.assertEqual(F(row["to_exact_s"])-F(row["from_exact_s"]),F(1,10**23))
        doc["events"]["x"]["at"]=2**53
        doc["window"][1]=2**53+4
        move=run(dict(job,step=1))["plan"]["changed"][1]
        self.assertEqual(move["to_exact_s"],str(2**53+1))
        doc["events"]["x"]["at"]="1/"+str(10**45+7)
        job["step"]="1/"+str(10**45+9)
        self.assertEqual(run(job)["code"],"OUTPUT_TIME_TOO_LONG")

    def test_joint_contributors(self):
        r=run(dict(JOB,ledger=True))
        shock=next(row for row in r["plan"]["changed"] if row["id"]=="shock")
        self.assertEqual(shock["contributors"],["fall","touch"])

    def test_impossible_and_noop(self):
        axes=deepcopy(JOB["axes"])
        axes[0]["min"]=7
        r=run(dict(JOB,axes=axes,keep=["rings"]))
        self.assertEqual((r["ok"],r["code"],r["feasible"]),(False,"NO_SOLUTION",0))
        r=run(dict(JOB,keep=["rings","wood"]))
        self.assertEqual((r["status"],r["feasible"],r["revision"]),
                         ("unchanged",1,r["base"]))

    def test_fractional_rate_and_audio_tail(self):
        doc=dict(schema=1,fps="30000/1001",hz=48000,window=[0,8],mix_tail="1/2",
                 events=dict(a=dict(kind="picture",at="6",length="1f"),
                             b=dict(kind="sound",at="7",length="1/4")),
                 limits=[dict(left="b",right="a",min="-6/5",max="-1/2")])
        axes=[dict(id="a",min=-9,max=9,prefer=7),dict(id="b",min=-12,max=12,prefer=8)]
        job=dict(op="solve",scene=doc,axes=axes,explain=True)
        sc=Scene(doc)
        legal=[]
        for x in range(-9,10):
            for y in range(-12,13):
                try:
                    materialize(sc,F(1001,30000),dict(a=x,b=y))
                    legal.append(((x-7)**2+(y-8)**2,x,y))
                except Failure:
                    pass
        r=run(job)
        self.assertEqual(r["feasible"],len(legal))
        self.assertEqual(r["world_bounds"]["b"]["multiple"],5)
        self.assertEqual(r["world_bounds"]["b"]["upper_cause"],["mix_tail","b"])
        cost,dx,dy=min(legal)
        self.assertEqual((r["error_squared"],r["local_steps"]),(cost,dict(a=dx,b=dy)))

    def test_unsampled_and_exclusive_end(self):
        doc=dict(schema=1,fps=10,hz=300,window=[0,2],
                 events=dict(a=dict(kind="event",at="1"),
                             b=dict(kind="picture",at="0.01",length="0.01")))
        axes=[dict(id=k,min=-10,max=10,prefer=10) for k in "ab"]
        r=run(dict(op="solve",axes=axes,scene=doc))
        self.assertEqual(r["world_steps"],dict(a=9,b=0))
        self.assertEqual(r["feasible"],20)

    def test_progression_algorithm(self):
        rng=Random(9876)
        def pair():
            return tuple(sorted([rng.randint(-18,18) for _ in range(2)]))
        for i in range(4000):
            u=(*pair(),rng.randint(1,10))
            v=(*pair(),rng.randint(1,10))
            diff=pair()
            a,b=rng.randint(-25,25),rng.randint(-25,25)
            nested=bool(i&1)
            legal=[]
            for x in range(u[0],u[1]+1):
                if x%u[2]:
                    continue
                for z in range(v[0],v[1]+1):
                    if z%v[2] or not diff[0]<=z-x<=diff[1]:
                        continue
                    y=z-x if nested else z
                    legal.append(((x-a)**2+(y-b)**2,x,y))
            got=search(u,v,diff,nested,(a,b))[:2]
            self.assertEqual(got,(len(legal),min(legal,default=None)),(u,v,diff,nested,a,b))

    def test_large_range_needs_no_grid(self):
        n=10**9
        total,best,groups,probes=search((-n,n,1),(-n,n,1),(-2*n,2*n),False,(333,77))
        self.assertEqual((total,best,groups),((2*n+1)**2,(0,333,77),1))
        self.assertLessEqual(probes,65)

    def test_zipapp(self):
        command=[sys.executable,"-B",str(ROOT/"bin/cuegraph.pyz"),"run","-"]
        raw=subprocess.check_output(command,input=json.dumps(JOB).encode(),timeout=10)
        self.assertEqual(json.loads(raw),run(JOB))


if __name__=="__main__":
    unittest.main()
