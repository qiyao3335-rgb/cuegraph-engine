"""Optional local video decoder bridge. Motion scoring stays inside CueGraph."""
from __future__ import annotations

from fractions import Fraction
import json
import os
from pathlib import Path
import subprocess as sp

from files import local
from signals import lag
from timeline import Failure, require


def _tool(cmd, code):
    try:
        p = sp.run(cmd, stdin=sp.DEVNULL, stdout=sp.PIPE, stderr=sp.DEVNULL,
                   timeout=75, check=False, creationflags=getattr(sp,"CREATE_NO_WINDOW",0))
    except sp.TimeoutExpired:
        raise Failure("DECODER_TIMEOUT")
    require(p.returncode == 0, code)
    return p.stdout


def _format(path):
    formats = {".mp4":"mov", ".mov":"mov", ".mkv":"matroska", ".webm":"matroska",
               ".avi":"avi"}
    require(path.is_file() and path.suffix.lower() in formats,"VIDEO_FILE")
    return formats[path.suffix.lower()]


def _shape(probe,path):
    meta = _tool([str(probe),"-v","error","-protocol_whitelist","file",
                  "-f",_format(path),"-select_streams","v:0",
                  "-show_entries","stream=width,height,avg_frame_rate","-of","json",
                  str(path)],"PROBE_FAILED")
    rows = json.loads(meta).get("streams",[])
    require(len(rows)==1, "VIDEO_STREAM")
    s = rows[0]
    rate = Fraction(s["avg_frame_rate"])
    require(0 < rate <= 1000 and 0 < s["width"] <= 16384 and 0 < s["height"] <= 16384,
            "VIDEO_METADATA")
    return s["width"],s["height"],rate


def _frames(decoder,path,start,stop,rect):
    x,y,w,h = rect
    filters = (f"trim=start_frame={start}:end_frame={stop},"
               f"crop={w}:{h}:{x}:{y}:exact=1,scale=32:18:flags=area,format=gray")
    raw = _tool([str(decoder),"-nostdin","-v","error","-xerror","-noautorotate",
                 "-protocol_whitelist","file","-f",_format(path),"-threads","2",
                 "-i",str(path),"-map","0:v:0","-an","-sn","-dn",
                 "-vf",filters,"-fps_mode","passthrough","-frames:v",str(stop-start),
                 "-threads","1","-pix_fmt","gray","-f","rawvideo","pipe:1"],"DECODE_FAILED")
    size = 32 * 18
    require(len(raw) == (stop-start)*size, "VIDEO_WINDOW",decoded=len(raw)//size)
    return [raw[i:i+size] for i in range(0,len(raw),size)]


def run(job,root,decoder):
    require(decoder, "LOCAL_DECODER_REQUIRED")
    decoder = Path(decoder)
    ext = ".exe" if os.name=="nt" else ""
    require(decoder.is_absolute() and decoder.name.lower()=="ffmpeg"+ext and
            decoder.is_file(), "DECODER_PATH")
    probe = decoder.with_name("ffprobe"+ext)
    require(probe.is_file(), "PROBE_PATH")
    required={"op","reference","observed","region","window","search"}
    require(required <= set(job) <= required|{"expected","max_mae","min_margin"}, "MOTION_FIELDS")
    paths=[local(root,job[k]) for k in ["reference","observed"]]
    for k,n in (("region",4),("window",2),("search",2)):
        require(isinstance(job[k],list) and len(job[k])==n and
                all(type(x) is int for x in job[k]), "MOTION_FIELDS")
    start,stop=job["window"]
    lo,hi=job["search"]
    require(0<=start<stop<=200000 and 3<=stop-start<=256 and
            -120<=lo<hi<=120 and start+lo>=0,"MOTION_WINDOW")
    before=[(p.stat().st_size,p.stat().st_mtime_ns) for p in paths]
    width,height,rate=_shape(probe,paths[0])
    require(_shape(probe,paths[1]) == (width,height,rate), "VIDEO_SHAPE_OR_RATE")
    x,y,w,h=job["region"]
    require(0<=x and 0<=y and w>0 and h>0 and x+w<=width and y+h<=height, "MOTION_REGION")
    first=start+min(0,lo)
    last=stop+max(0,hi)
    a,b=[_frames(decoder,p,first,last,job["region"]) for p in paths]
    require(before==[(p.stat().st_size,p.stat().st_mtime_ns) for p in paths],"VIDEO_CHANGED")
    result=lag(a,b,[lo,hi],[start-first,stop-first],job.get("expected"),
               job.get("max_mae"),job.get("min_margin",0))
    result.update(op="motion",unit="decoded_frames",average_fps=str(rate),
                  region=job["region"],window=job["window"],sample_size=[32,18],
                  raw_pipe_bytes=2*len(a)*32*18)
    return result
