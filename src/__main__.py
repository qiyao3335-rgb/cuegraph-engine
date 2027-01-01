"""CueGraph CLI. UTF-8 JSON in, one bounded result per request."""
import argparse
import re
from pathlib import Path
import sys
from engine import VERSION, OPERATIONS, INPUT_ERRORS, run, error, encode
from files import local, load, json_value
from timeline import Failure, require

LIMIT = 16*1024*1024


def line(data):
    try:
        record = encode(data)
    except INPUT_ERRORS:
        data = {"ok":False,"code":"ENCODING"}
        record = encode(data)
    sys.stdout.buffer.write(record)
    sys.stdout.buffer.flush()
    return 0 if data.get("ok") is True else 2


def parse(data):
    require(len(data) <= LIMIT, "DOCUMENT_TOO_LARGE", limit=LIMIT)
    return json_value(data.decode("utf-8-sig"))


def stream(root,decoder):
    # No network and no daemon. A process exists only for the length of this input.
    status = 0
    while raw := sys.stdin.buffer.readline(LIMIT+1):
        if len(raw) > LIMIT:
            return line({"ok":False,"code":"DOCUMENT_TOO_LARGE"})
        try:
            status = max(status,line(run(parse(raw),root,decoder=decoder)))
        except INPUT_ERRORS as exc:
            status = max(status,line(error(exc)))
    return status


def resolve(args,root):
    if args.mode == "run":
        if args.items in ([],["-"]):
            return parse(sys.stdin.buffer.read(LIMIT+1))
        require(len(args.items)==1,"ONE_JOB_PATH")
        return load(local(root,args.items[0]))
    if args.mode == "craft":
        require(len(args.items)==3,"CRAFT_ARGS")
        scene,event,shift = args.items
        job = dict(op="craft", scene=scene, move={event:shift}, keep=args.keep)
        for k in ("out","evidence","manifest","base"):
            if getattr(args,k) is not None:
                job[k] = getattr(args,k)
        return job
    if args.mode == "demo":
        if len(args.items)==1 and args.items[0] in ("solve","sweep","frame","shutter"):
            from engine import _example
            return _example(args.items[0])
        require(not args.items, "DEMO_ARGS")
        return dict(op="craft",scene="@example",move={"fall":"12f"},
                    keep=["axe","bank","bed","caption"],evidence="@example")
    raise Failure("COMMAND")


def main():
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    parser.add_argument("mode",nargs="?",default="help",
                        choices=["demo","run","craft","stream","focus","help"])
    parser.add_argument("items",nargs="*",metavar="ARG")
    parser.add_argument("--root",default=".",help="root for local file arguments")
    parser.add_argument("--ffmpeg",help="explicit absolute path for the optional motion decoder")
    parser.add_argument("--write", action="store_true",
                        help="allow explicitly requested local outputs and history updates")
    parser.add_argument("--keep",action="append",default=[])
    for name in ("out","evidence","manifest","base"):
        parser.add_argument("--"+name)
    args,unknown = parser.parse_known_intermixed_args()
    if (args.mode == "craft" and len(args.items)==2 and len(unknown)==1 and
        re.fullmatch(r"-[0-9]+(?:[./][0-9]+)?(?:f|ms|s|samples)?",unknown[0])):
        args.items.extend(unknown)
    elif unknown:
        return line({"ok":False,"code":"UNKNOWN_ARGUMENT"})
    try:
        root = Path(args.root).resolve()
        require(root.is_dir(), "WORKSPACE_MISSING")
        if args.mode != "craft":
            require(not (args.keep or any(getattr(args,k) is not None for k in
                                          ("out","evidence","manifest","base"))),"CRAFT_ONLY_FLAG")
        if args.mode == "stream":
            require(not args.items and not args.write,"READ_ONLY_STREAM")
            return stream(root,args.ffmpeg)
        if args.mode == "focus":
            from spatial import focus
            require(len(args.items) in (1,2) and not args.write, "FOCUS_ARGS")
            name = args.items.pop(0)
            args.mode = "run"
            return line(focus(resolve(args,root),name))
        if args.mode == "help":
            require(len(args.items) <= 1 and all(k in OPERATIONS for k in args.items), "UNKNOWN_OP")
            return line({"ok":True,"version":VERSION,"examples":[
                "demo", "demo solve", "demo shutter", "demo frame",
                "craft @example fall 12f --keep caption", "focus title views.json",
                "run job.json", "run -", "stream"],
                "input":"UTF-8 JSON object. Supply op plus required fields. Optional fields in [].",
                "operations":{k:OPERATIONS[k] for k in args.items} if args.items else OPERATIONS})
        job = resolve(args,root)
        return line(run(job,root,args.write,decoder=args.ffmpeg))
    except INPUT_ERRORS as exc:
        return line(error(exc))


if __name__ == "__main__":
    raise SystemExit(main())
