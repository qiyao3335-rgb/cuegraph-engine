"""Run one frozen group on Windows. Scoring uses the saved CSV, never live guesses."""
import argparse
import csv
import hashlib
import json
from math import isfinite
import os
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import winreg

HERE=Path(__file__).resolve().parent
ROOT=HERE.parent
sys.path.insert(0,str(HERE))
sys.path.insert(0,str(ROOT/"qa"))
import freeze
from winmeasure import measure

UNITS=dict(T="fast",D="space",C="space",P="over",S="align")
ADAPTERS=dict(T=["check_media.py"],D=["godot_sweep.gd","check_sweep.py"],
              C=["blender_frame.py","check_frame.py"],
              S=["scipy_align.py","check_align.py"],P=["pillow_over.py","check_over.py"])
FIELDS=["case","trial","side","order","valid","returncode","elapsed_ms","cpu_cycles",
        "peak_working_set_bytes","peak_commit_bytes","cpu_ms","read_bytes","write_bytes",
        "loops","warm_ns","answer","detail"]


def digest(path):
    with Path(path).open("rb") as f:
        return hashlib.file_digest(f,"sha256").hexdigest()


def metadata(group, program, host, pin):
    scripts=[Path(__file__),ROOT/"qa"/"winmeasure.py"]+[HERE/path for path in ADAPTERS[group]]
    if group=="S":
        import numpy,scipy
        version=f"Python {platform.python_version()}, NumPy {numpy.__version__}, SciPy {scipy.__version__}"
    elif group=="P":
        import numpy,PIL
        version=f"Python {platform.python_version()}, Pillow {PIL.__version__}, NumPy {numpy.__version__}"
    else:
        opt="-version" if group=="T" else "--version"
        header=subprocess.check_output([str(host),opt],timeout=30,stderr=subprocess.STDOUT,
                                       creationflags=subprocess.CREATE_NO_WINDOW)
        version=header.decode("utf-8","replace").strip().splitlines()[0]
    with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
        processor=winreg.QueryValueEx(key,"ProcessorNameString")[0].strip()
    return dict(protocol=pin,group=group,host_version=version,host_sha256=digest(host),
                cuegraph=program.name,cuegraph_sha256=digest(program),
                scripts={p.relative_to(ROOT).as_posix():hashlib.sha256(
                        p.read_text("utf-8").encode("utf-8")).hexdigest() for p in scripts},
                processor=processor,
                system=platform.platform(),arch=platform.machine(),logical_cpus=os.cpu_count(),
                harness_python=platform.python_version())


def answer_json(raw):
    lines=raw.splitlines()
    matching=[s[10:] for s in lines if s.startswith(b"CG_RESULT ")]
    if not matching and len(lines)==1:
        matching=lines
    if len(matching)!=1:
        raise ValueError("Missing unambiguous JSON answer")
    return json.loads(matching[0])


class Job:
    def __init__(self,row,folder,program,host):
        self.row=row
        self.g=g=row["id"][0]
        self.folder=folder
        self.task=t=row["task"]
        self.program=program
        self.host=host
        self.env=os.environ.copy()
        for key in ("TEMP","TMP","APPDATA","LOCALAPPDATA"):
            self.env[key]=str(folder)
        # Empty isolated host directories. External software gets no answer or seed.
        self.inputs=[]
        chunks=iter(freeze.logical(row))
        settings=next(chunks)
        if g in ("D","C"):
            self.input("job.json",settings)
            if g=="D":
                (folder/"empty").mkdir()
                from check_sweep import check
            else:
                from check_frame import check
            self.check=check
        elif g=="T":
            self.input("track."+t["op"],next(chunks))
        elif g=="S":
            self.input("a.pcm",next(chunks))
            self.input("b.pcm",next(chunks))
            from check_align import check
            self.check=check
        else:
            from check_over import oracle
            for i,chunk in enumerate(chunks):
                self.input(f"in{i}.rgba",chunk)
            self.expected=oracle(t)
        # The optional binaries and external host must see identical input bytes.
        self.pins=[digest(folder/f) for f in self.inputs]

    def input(self,name,data):
        (self.folder/name).write_bytes(data)
        self.inputs.append(name)

    def command(self,side,warm,out):
        g,task=self.g,self.task
        ref=side=="ref"
        program=self.host if ref else self.program
        args=[program]
        if g=="T":
            if ref:
                from check_media import ffmpeg_args
                args=ffmpeg_args(program,task,self.inputs[0],out)
            else:
                args.extend([task["op"],*self.inputs,out,task["ticks"]])
                if task["op"]=="wav":
                    args.append(task["mode"])
        elif g in ("D","C"):
            if ref and g=="D":
                args.extend(["--headless","--path",self.folder/"empty",
                             "--script",HERE/"godot_sweep.gd","--"])
            if ref and g=="C":
                args.extend(["--background","--factory-startup","--disable-autoexec",
                             "--python-exit-code","2","--python",HERE/"blender_frame.py","--"])
            # Godot resolves relative paths against its empty project.
            args.append(self.folder/self.inputs[0] if ref else self.inputs[0])
        elif g=="S":
            if ref:
                args.extend(["-I","-B",HERE/"scipy_align.py"])
            args.extend(self.inputs)
            args.extend(task[k] for k in ("rate","max_lag","min_score","min_margin"))
        elif g=="P":
            if ref:
                args.extend(["-I","-B",HERE/"pillow_over.py"])
            args.extend([task["width"],task["height"],out,*self.inputs])
        if warm:
            args.append("--warm")
        return list(map(str,args))

    def validate(self,side,out,raw,warm):
        path=self.folder/out
        if self.g=="T":
            from check_media import check
            valid=check(self.task,path)
            if side=="cg":
                r=answer_json(raw)
                valid=(valid and r.get("ok") is True and r.get("verified") is True
                       and r.get("ticks")==self.task["ticks"])
            return valid,digest(path),{},None
        result=answer_json(raw)
        timings={}
        if warm:
            loops=result["loops"]
            samples=result["warm_ns"]
            if (type(loops) is not int or loops<=0 or not isinstance(samples,list)
                    or len(samples)!=9 or any(type(t) not in (int,float) or
                                             not isfinite(t) or t<=0 for t in samples)):
                raise ValueError("Invalid timing blocks")
            timings=dict(loops=loops,warm_ns=" ".join(map(str,samples)))
        if self.g=="P":
            from check_over import max_errors
            actual=path.read_bytes()
            rgb,alpha=max_errors(self.expected,actual)
            valid=result.get("ok") is True and alpha==0 and rgb<=len(self.inputs)-1
            return valid,hashlib.sha256(actual).hexdigest(),timings,f"rgb={rgb} alpha={alpha}"
        keys={"C":["distance"],"D":["collider","time"],"S":["ok","lag_samples"]}[self.g]
        required={k:result[k] for k in keys}
        valid=self.check(self.task,required)
        return valid,freeze.canonical(required).decode(),timings,None

    def trial(self,side,trial,order):
        warm=trial=="warm"
        suffix=self.task["op"] if self.g=="T" else "rgba"
        out=f"o{trial}{order}.{suffix}"
        command=self.command(side,warm,out)
        record={"case":self.row["id"],"side":side,"trial":trial,"order":order,"valid":0}
        try:
            result=measure(command,cwd=self.folder,env=self.env)
            raw,err=result.pop("stdout"),result.pop("stderr")
            record.update(result)
            if result["returncode"]!=0:
                print(record["case"],side,trial,(err or raw)[:240],file=sys.stderr)
                record.update(detail="child error")
            else:
                valid,answer,timing,detail=self.validate(side,out,raw,warm)
                record.update(valid=int(valid),answer=answer,detail=detail or "",**timing)
            if [digest(self.folder/f) for f in self.inputs]!=self.pins:
                raise RuntimeError("A measured process modified an input")
        except (OSError,ValueError,KeyError,IndexError,TypeError,subprocess.TimeoutExpired) as e:
            print(record["case"],side,trial,str(e)[:240],file=sys.stderr)
            record.update(valid=0,detail=type(e).__name__)
        finally:
            # The folder is fresh, contains only the harness's synthetic inputs and outputs.
            (self.folder/out).unlink(missing_ok=True)
        return record


def run(args):
    g=args.group
    program=ROOT/"bin"/("cuegraph-"+UNITS[g]+".exe")
    host=Path(sys.executable if g in "PS" else args.host or
              shutil.which({"T":"ffmpeg","D":"godot","C":"blender"}[g]) or "").resolve()
    if not program.is_file() or not host.is_file():
        raise SystemExit("Build the Windows worker and supply the direct host executable")
    pin=freeze.verify()
    m=metadata(g,program,host,pin)
    dest=args.out
    dest.mkdir(parents=True,exist_ok=True)
    prefix=("smoke-" if args.smoke else "raw-")+g
    csv_file=dest/(prefix+".csv")
    meta_file=dest/(prefix+".json")
    if meta_file.exists() or csv_file.exists():
        raise SystemExit("Choose a fresh output directory, reports are never replaced")
    with meta_file.open("x",encoding="utf-8",newline="\n") as out:
        json.dump(m,out,ensure_ascii=False,indent=2)
        out.write("\n")
    with csv_file.open("x",encoding="utf-8",newline="") as stream:
        writer=csv.DictWriter(stream,fieldnames=FIELDS,lineterminator="\n")
        writer.writeheader()
        for i,row in enumerate(freeze.GROUPS[g].cases()):
            if args.smoke and row["id"] not in args.smoke:
                continue
            with TemporaryDirectory(prefix="cg-bench-") as scratch:
                job=Job(row,Path(scratch).resolve(),program,host)
                trials=[1] if args.smoke else list(range(1,7))
                if g!="T":
                    trials.append("warm")
                invalid=0
                for j,trial in enumerate(trials):
                    pair=("cg","ref") if (i+j)%2==0 else ("ref","cg")
                    for order,side in enumerate(pair,1):
                        data=job.trial(side,trial,order)
                        writer.writerow(data)
                        invalid+=int(not data["valid"])
                stream.flush()
                print(row["id"],"invalid",invalid,flush=True)
    if m["cuegraph_sha256"]!=digest(program) or m["host_sha256"]!=digest(host):
        raise RuntimeError("Program changed while measurements were running")


if __name__=="__main__":
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("group",choices=UNITS)
    p.add_argument("--host",type=Path,help="Direct FFmpeg, Godot or Blender executable")
    p.add_argument("--out",type=Path,required=True)
    p.add_argument("--smoke",nargs="+",help="Selected case IDs, one pair only, not for scoring")
    run(p.parse_args())
