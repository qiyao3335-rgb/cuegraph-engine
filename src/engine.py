"""Headless agent operations for local creative projects."""
from __future__ import annotations
from pathlib import Path
import json
import sys
import zipfile

from timeline import Scene, Failure, require, verify
from files import local, load, create, audit, inventory, json_value

VERSION = "0.3.0"
OPERATIONS = {
    "inspect": "scene [find, offset, limit]  list matching IDs and clocks",
    "query": "scene id  trace the clock dependency",
    "advise": "scene id [requested, rates]  return feasible offsets without rounding",
    "solve": "scene axes [step, keep, explain, ledger, base, out, manifest, evidence]  optimize two local offsets with exact frame and audio constraints",
    "craft": "scene move [keep, evidence, manifest, base, out]  resolve labels, plan and check",
    "plan": "scene edit  full impact ledger",
    "check": "scene edit evidence  validate recorded observations",
    "commit": "scene edit out [evidence, manifest]  save a fresh JSON scene",
    "srt": "src shift [fps, hz, only, out]  re-time whole file or 1-based inclusive cue range",
    "wav": "src shift [fps, mode, out]  shift one interleaved PCM stem",
    "layers": "viewport layers  area and opacity after occlusion",
    "over": "layers [mode, probe, out]  stack and position RGB8/RGBA8 PNGs in stored values or linear sRGB",
    "sweep": "p v duration boxes [half, clock, explain]  continuous contact, sample timing and clock.shutter_degrees exposure",
    "frame": "viewport camera points [insets, duration, explain]  minimum camera retreat for a whole shot",
    "project": "viewport camera objects  project parallel cards, then measure occlusion",
    "place": "viewport [w,h], size [w,h], prefer [x,y], avoid [[x,y,w,h],...], optional insets [left,top,right,bottom] and gap, integer pixels",
    "lag": "reference observed search [window, expected, max_mae, min_margin]  measure delay",
    "align": "reference observed rate max_lag [min_score, min_margin]  align two mono recordings with confidence and polarity",
    "motion": "reference observed region window search [expected, max_mae, min_margin]  decoded frames; needs --ffmpeg",
    "inventory": "files [out]  record local file identities without copying media",
    "audit": "manifest  detect missing and changed media",
    "gate": "scene edit evidence manifest  read-only readiness check; never switches a live feed",
    "history.create": "path scene  start a local history",
    "history.get": "path [seq, revision]  read a previous scene",
    "history.info": "path  read latest sequence number and revision",
    "history.append": "path base_seq base shift  compare and append",
    "history.append_many": "path base_seq base shifts  check each edit and save all at once",
    "batch": "jobs  independent read-only checks, one result per job",
}

def _fields(job, required, optional=""):
    needed = set(required.split())
    allowed = needed | set(optional.split()) | {"op"}
    require(needed <= set(job) <= allowed, "JOB_FIELDS",
            missing=sorted(needed-set(job)), extra=sorted(set(job)-allowed))


def _example(name):
    path = "example/" + name + ".json"
    archive = Path(__file__).resolve().parent
    if archive.is_file():
        with zipfile.ZipFile(archive) as z:
            return json_value(z.read(path).decode("utf-8"))
    return load(archive.parent / path)


def _document(root, value, kind=""):
    if isinstance(value, str):
        if value == "@example" and kind in ("scene", "edit", "observed"):
            return _example(kind)
        return load(local(root, value))
    return value


def _resolve(sc, token):
    require(isinstance(token, str) and token.strip(), "EVENT_NAME")
    if token.startswith("id:") and token in sc.events and token[3:] in sc.events:
        raise Failure("AMBIGUOUS_NAME",id=token,candidates=[token[3:],token],count=2)
    if token.startswith("id:") and token not in sc.events:
        require(token[3:] in sc.events, "UNKNOWN_EVENT", id=token[3:])
        return token[3:]
    q = token.casefold().strip()
    labels = [(name, event.get("label","").casefold()) for name,event in sc.events.items()]
    candidates = [n for n,v in labels if v.strip() == q or n == token]
    if not candidates:
        candidates = [n for n,v in labels if q in v or q in n.casefold()]
    if len(candidates) != 1:
        raise Failure("AMBIGUOUS_NAME" if candidates else "UNKNOWN_EVENT",
                      id=token, candidates=candidates[:12], count=len(candidates))
    return candidates[0]


def _summary(plan):
    groups = {}
    for row in plan["changed"]:
        if "ticks" in row:
            groups.setdefault((row["kind"],row["ticks"]),[]).append(row["id"])
    return {
        "revision": plan["revision"], "changed": len(plan["changed"]),
        "offsets": [{"kind": k, "ticks": t, "count": len(v), "ids": v[:8]}
                    for (k,t),v in groups.items()][:12],
        "offset_groups":len(groups), "locked": len(plan["locked"]),
        "frame_ranges":plan["frame_ranges"][:8], "sample_ranges":plan["sample_ranges"][:8],
        "range_counts":[len(plan["frame_ranges"]),len(plan["sample_ranges"])],
    }


def _craft(sc, job):
    from advice import advise
    move, keep = job["move"], job.get("keep", [])
    require(isinstance(move,dict) and move and isinstance(keep,list), "MOVE_FIELDS")
    shift = {}
    for token, value in move.items():
        name = _resolve(sc, token)
        require(name not in shift, "DUPLICATE_MOVE", id=name)
        shift[name] = value
    fixed = {_resolve(sc,t) for t in keep}
    try:
        target, plan = sc.apply({"base":job.get("base", sc.revision), "shift":shift})
    except Failure as err:
        if len(shift) == 1 and err.record["code"] in (
                "CONFLICT","OFF_GRID","OUT_OF_WINDOW","ZERO_MOVE","MIX_TAIL_TRUNCATED"):
            try:
                name, value = next(iter(shift.items()))
                err.record["advice"] = advise(sc, name, value)
            except Failure:
                pass
        raise
    for r in plan["changed"]:
        if r["id"] in fixed:
            raise Failure("KEEP_VIOLATION",id=r["id"],cause=r["cause"],path=sc.path(r["id"]))
    # A user-specified guard must be measured as well if evidence is supplied.
    plan["locked"] += sorted(fixed - set(plan["locked"]))
    return target,plan


_SCENE_OPS = {
    "inspect": ("scene", "find offset limit"),
    "query": ("scene id", ""),
    "advise": ("scene id", "requested rates"),
    "solve": ("scene axes", "step keep explain ledger base out manifest evidence"),
    "craft": ("scene move", "keep base manifest evidence out"),
    "plan": ("scene edit", ""),
    "commit": ("scene edit out", "manifest evidence"),
    "gate": ("scene edit manifest evidence", ""),
    "check": ("scene edit evidence", ""),
}


def _timeline(root, job, write):
    op = job["op"]
    _fields(job,*_SCENE_OPS[op])
    if "out" in job:
        require(write, "WRITE_DISABLED")
        require(op not in ("craft","solve") or "base" in job, "EXPLICIT_BASE_REQUIRED")
    sc = Scene(_document(root,job["scene"],"scene"))
    if op == "inspect":
        offset,limit,find = job.get("offset",0), job.get("limit",16), job.get("find","")
        require(type(offset) is int and offset >= 0 and type(limit) is int and 1 <= limit <= 100
                and isinstance(find,str), "QUERY_RANGE")
        match = find.casefold()
        ids = [n for n,e in sc.events.items() if match in n.casefold() or
               match in e.get("label","").casefold()]
        return dict(ok=True,op=op,revision=sc.revision,events=len(sc.events),matched=len(ids),
                    fps=str(sc.fps),hz=int(sc.hz),
                    items=[{"id":n,"kind":sc.events[n]["kind"],
                            "label":sc.events[n].get("label",n),"at":str(sc.at[n]),
                            "locked":sc.events[n].get("locked",False)}
                           for n in ids[offset:offset+limit]])
    if op == "query":
        return dict(ok=True,op=op,revision=sc.revision,event=sc.describe(_resolve(sc,job["id"])))
    if op == "advise":
        from advice import advise
        return dict(advise(sc,_resolve(sc,job["id"]),job.get("requested"),job.get("rates",[])),op=op)
    if op == "solve":
        from duet import solve
        require(job.get("base",sc.revision)==sc.revision,"STALE_REVISION",current=sc.revision)
        keep=job.get("keep",[])
        require(isinstance(keep,list) and all(type(job.get(k,False)) is bool
                                              for k in ("explain","ledger")), "SOLVE_FIELDS")
        target,plan,info,bounds=solve(sc,job["axes"],job.get("step","1f"),
                                      {_resolve(sc,t) for t in keep})
    elif op == "craft":
        target,plan = _craft(sc,job)
    else:
        target,plan = sc.apply(_document(root,job["edit"],"edit"))
    if op == "plan":
        return plan
    result = {"ok":True,"op":op,"base":sc.revision,**_summary(plan)}
    unsampled = [r["id"] for r in plan["changed"] if r.get("unsampled")]
    if unsampled:
        result.update(unsampled=unsampled[:12],unsampled_count=len(unsampled))
    if op == "craft":
        result["moves"] = [{"id":r["id"], "from_s":r["from_s"],
                            "to_s":r["to_s"], "delta_s":r["delta_s"]}
                           for r in plan["changed"] if r["id"] == r["cause"]][:8]
        result["protected_ids"] = plan["locked"][:12]
    result["status"] = "planned"
    if op == "solve":
        result.update(info)
        if job.get("explain"):
            result.update(bounds)
        if job.get("ledger"):
            result["plan"]=plan
        if not plan["changed"]:
            result["status"]="unchanged"
            require("out" not in job, "UNCHANGED")
    if "manifest" in job:
        checked = audit(root,_document(root,job["manifest"]))
        if not checked["ok"]:
            return {**checked,"op":op,"ready":False}
        result["assets_checked"] = checked["checked"]
    if "evidence" in job:
        checked = verify(plan,_document(root,job["evidence"],"observed"),sc.events,
                         complete=op=="gate")
        if not checked["ok"]:
            return {**checked,"op":op,"code":"EVIDENCE_MISMATCH","ready":False}
        if op == "check":
            return checked
        result.update(status="recorded_offsets_matched", observations=checked["checked"])
    if op == "gate":
        result["ready"] = True
    if "out" in job:
        out = local(root,job["out"])
        require(out.suffix.lower() == ".json", "SCENE_EXTENSION")
        data = encode(target.doc)
        require(len(data) <= 16*1024*1024, "DOCUMENT_TOO_LARGE")
        create(out,data)
        result.update(scene_written=True,bytes=len(data))
    return result


def _media(root,job,write):
    import media
    args = job.copy()
    if "out" in args:
        require(write, "WRITE_DISABLED")
        out = local(root,args["out"])
        require(out.suffix.lower() == "."+job["op"], "MEDIA_EXTENSION")
        args["out"] = str(out)
    args["src"] = str(local(root,args.get("src")))
    if "scene" in args or "edit" in args:
        require("scene" in args and "edit" in args and "plan" not in args, "SCENE_EDIT_REQUIRED")
        sc = Scene(_document(root,args.pop("scene"),"scene"))
        _,args["plan"] = sc.apply(_document(root,args.pop("edit"),"edit"))
        args["event"] = _resolve(sc,args.get("event"))
    elif "plan" in args:
        args["plan"] = _document(root,args["plan"])
    response = media.run(args)
    if response.get("ok") and "plan" in args:
        response["timing_source"] = ("recomputed_scene_edit" if "scene" in job
                                      else "provided_plan")
        response["plan_revision"] = args["plan"]["revision"]
    return response


def _dispatch(root,job,write=False,nested=False,decoder=None):
    require(isinstance(job,dict) and type(job.get("op")) is str, "JOB")
    op = job["op"]
    require(op in OPERATIONS, "UNKNOWN_OP")
    if op in _SCENE_OPS:
        return _timeline(root,job,write)
    if op in ("wav","srt"):
        return _media(root,job,write)
    if op == "over":
        import plates
        _fields(job,"layers","mode probe out")
        return plates.run(root,job,write)
    if op in ("layers","project"):
        import spatial
        return spatial.run(job)
    if op == "sweep":
        import sweep
        _fields(job,"p v duration boxes","half clock explain")
        return sweep.run(job)
    if op == "frame":
        import framing
        _fields(job,"viewport camera points","insets duration explain")
        return framing.run(job)
    if op == "place":
        import placement
        return placement.run(job)
    if op == "motion":
        import footage
        return footage.run(job,root,decoder)
    if op == "lag":
        import signals
        return signals.run({**job,**{k:_document(root,job[k]) for k in ("reference","observed")
                                      if k in job}})
    if op == "align":
        import alignment
        _fields(job,"reference observed rate max_lag","min_score min_margin")
        return alignment.run(job,root)
    if op == "inventory":
        _fields(job,"files","out")
        if "out" in job:
            require(write, "WRITE_DISABLED")
        data = inventory(root,job["files"])
        result = dict(ok=True,op=op,revision=data["revision"],count=len(data["files"]),
                      bytes_linked=sum(v["bytes"] for v in data["files"].values()))
        if "out" not in job:
            result["manifest"] = data
        else:
            dst = local(root,job["out"])
            require(dst.suffix.lower()==".json","MANIFEST_EXTENSION")
            payload = encode(data)
            require(len(payload) <= 16*1024*1024, "DOCUMENT_TOO_LARGE")
            create(dst,payload)
            result.update(bytes_written=len(payload))
        return result
    if op == "audit":
        _fields(job,"manifest")
        return audit(root,_document(root,job["manifest"]))
    if op.startswith("history."):
        import history
        if op not in ("history.get","history.info"):
            require(write,"WRITE_DISABLED")
        args = job.copy()
        path = local(root,job.get("path"))
        require(path.suffix.lower()==".cgh", "HISTORY_EXTENSION")
        args["path"] = str(path)
        if "scene" in args:
            args["scene"] = _document(root, args["scene"],"scene")
        return dict(history.run(args),op=op)
    _fields(job,"jobs")
    require(not nested and isinstance(job["jobs"],list) and 1<=len(job["jobs"])<=64,
            "BATCH_SIZE")
    results = [run(item,root,write=False,nested=True,decoder=decoder) for item in job["jobs"]]
    return {"ok":all(r["ok"] for r in results), "op":"batch", "results":results}


def encode(data):
    return (json.dumps(data,ensure_ascii=False,separators=(",",":"),allow_nan=False)
            + "\n").encode("utf-8")


def error(err):
    if isinstance(err,Failure):
        return err.record
    if isinstance(err,OSError):
        return {"ok":False,"code":"IO","errno":err.errno}
    return {"ok":False,"code":"INVALID_INPUT","type":type(err).__name__}


INPUT_ERRORS = (OSError,ValueError,TypeError,KeyError,AttributeError,OverflowError,RecursionError,
                IndexError,ZeroDivisionError)


def run(job,root=None,write=False,nested=False,decoder=None):
    """Run one JSON-compatible request. File arguments are relative to root."""
    try:
        base = Path.cwd() if root is None else Path(root)
        require(base.is_dir(), "WORKSPACE_MISSING")
        require(type(write) is bool, "WRITE_FLAG")
        return _dispatch(base.resolve(),job,write,nested,decoder)
    except INPUT_ERRORS as exc:
        return error(exc)
