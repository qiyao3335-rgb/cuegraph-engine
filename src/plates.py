"""Place PNG layers at integer offsets and evaluate straight-alpha source-over."""
from contextlib import ExitStack
from hashlib import sha256

from files import create, local
import png8
from timeline import require


def _decode(v):
    c = v / 255
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


LINEAR = tuple(map(_decode,range(256)))


def _encode(c):
    v = c * 12.92 if c <= 0.0031308 else 1.055 * c ** (1/2.4) - 0.055
    return min(255, int(v*255 + 0.5))


def _stored(dst, active):
    for x0, x1, dx, row, opacity in active:
        start, stop = (x0-dx)*4, (x1-dx)*4
        if opacity == 255 and row[start+3:stop:4].count(255) == x1-x0:
            dst[x0*4:x1*4] = row[start:stop]
            continue
        for i in range(x0*4, x1*4, 4):
            k = i - dx*4
            a = (row[k+3] * opacity + 127) // 255
            if not a:
                continue
            if a == 255 or not dst[i+3]:
                dst[i:i+3] = row[k:k+3]
                dst[i+3] = a
                continue
            s, d = a*255, dst[i+3]*(255-a)
            w = s+d
            for off in range(3):
                dst[i+off] = (row[k+off]*s + dst[i+off]*d + w//2) // w
            dst[i+3] = (w+127)//255


def _linear(dst, active):
    # Walk front to back. Opaque pixels terminate the ray. Keep full precision
    # throughout this stack and apply the transfer function only to RGB.
    if not active:
        return
    front = active[::-1]
    for x in range(min(a[0] for a in active), max(a[1] for a in active)):
        i = x*4
        r = g = b = alpha = 0.0
        trans = 1.0
        for x0, x1, dx, row, opacity in front:
            if x0 <= x < x1:
                k = i - dx*4
                a = row[k+3] * opacity / 65025
                if not a:
                    continue
                weight = trans*a
                r += weight * LINEAR[row[k]]
                g += weight * LINEAR[row[k+1]]
                b += weight * LINEAR[row[k+2]]
                alpha += weight
                trans *= 1-a
                if not trans:
                    break
        if not alpha:
            continue
        weight = trans * (dst[i+3]/255)
        alpha += weight
        dst[i] = _encode((r + weight*LINEAR[dst[i]])/alpha)
        dst[i+1] = _encode((g + weight*LINEAR[dst[i+1]])/alpha)
        dst[i+2] = _encode((b + weight*LINEAR[dst[i+2]])/alpha)
        dst[i+3] = min(255, int(255*alpha + 0.5))


def _xy(v):
    return isinstance(v,list) and len(v)==2 and all(type(n) is int and abs(n)<=2**31 for n in v)


def _layer(root, stack, item):
    if isinstance(item,str):
        item = {"src":item}
    require(isinstance(item,dict) and "src" in item and set(item) <= {"src","at","opacity8"},
            "PNG_LAYER")
    at, opacity = item.get("at",[0,0]), item.get("opacity8",255)
    require(_xy(at) and type(opacity) is int and 0 <= opacity <= 255, "PNG_PLACEMENT")
    p = local(root,item["src"])
    require(p.suffix.lower()==".png" and p.is_file(), "PNG_INPUT")
    require(p.stat().st_size <= png8.MAX_FILE, "PNG_TOO_LARGE")
    fp = stack.enter_context(p.open("rb"))
    w,h,stride = png8.header(fp)
    return w,h,*at,opacity,png8.rows(fp,w,h,stride)


def run(root, job, write):
    out = None
    if "out" in job:
        require(write, "WRITE_DISABLED")
        out = local(root,job["out"])
        require(out.suffix.lower()==".png", "PNG_EXTENSION")
        require(not out.exists(), "OUTPUT_EXISTS")
    layers = job["layers"]
    mode = job.get("mode","stored")
    require(isinstance(layers,list) and 2 <= len(layers) <= 16 and isinstance(layers[0],str),
            "PNG_LAYERS")
    require(mode in ("stored","linear-srgb"), "PNG_MODE")
    blend = _stored if mode=="stored" else _linear
    with ExitStack() as stack:
        base, *others = [_layer(root,stack,item) for item in layers]
        w,h,_,_,_,rows = base
        require(sum(a[0]*a[1] for a in [base,*others]) <= 4*png8.MAX_PIXELS,"PNG_PIXEL_LIMIT")
        probes = job.get("probe",[])
        require(isinstance(probes,list) and len(probes)<=64 and all(
            _xy(v) and 0<=v[0]<w and 0<=v[1]<h for v in probes), "PNG_PROBE")
        requested = {}
        for i,(x,y) in enumerate(probes):
            requested.setdefault(y,[]).append((i,x))
        values = [None]*len(probes)
        digest = sha256()
        for _,sh,_,dy,_,stream in others:
            for _ in range(min(sh,-dy)):
                next(stream)

        def composed():
            for y,dst in enumerate(rows):
                active = []
                for sw,sh,dx,dy,opacity,stream in others:
                    if 0 <= y-dy < sh:
                        row = next(stream)
                        x0,x1 = max(0,dx), min(w,dx+sw)
                        if opacity and x0<x1:
                            active.append((x0,x1,dx,row,opacity))
                blend(dst,active)
                digest.update(dst)
                for i,x in requested.get(y,()):
                    values[i] = list(dst[4*x:4*x+4])
                yield dst
            # Check CRCs and stream lengths even for invisible and clipped rows.
            for *_,stream in others:
                for _ in stream:
                    pass

        if out:
            data = png8.encode(w,h,composed())
        else:
            for _ in composed():
                pass
    result = dict(ok=True,op="over",mode=mode,width=w,height=h,layers=len(layers),
                  rgba_sha256=digest.hexdigest(),probe_rgba=values,written=False)
    if out:
        create(out,data)
        result.update(written=True,bytes=len(data),png_sha256=sha256(data).hexdigest())
    return result
