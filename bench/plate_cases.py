"""Twenty deterministic, raw straight-alpha RGBA8 layer stacks. Bottom first."""


def cases():
    specs = [
        ("Retain hidden colour under two empty layers", 1, 1, "zero zero"),
        ("A single transparent light over empty film", 1, 1, "zero ramp"),
        ("A hard cut at an odd width", 319, 91, "opaque cut"),
        ("Replace every pixel with a solid plate", 320, 180, "random opaque"),
        ("A 50 percent wash on a photograph", 640, 360, "opaque half"),
        ("Soft mask on a transparent canvas", 511, 337, "zero random"),
        ("Coverage barely above the noise floor", 257, 193, "faint faint"),
        ("Nearly opaque transition", 853, 480, "opaque dense"),
        ("Opposing alpha ramps", 256, 256, "ramp reverse"),
        ("Transparent padding around an inset", 720, 480, "random inset"),
        ("Portrait with two veils", 540, 960, "opaque random ramp"),
        ("An empty middle layer", 384, 216, "ramp zero half"),
        ("An opaque card between two cut-outs", 771, 401, "cut opaque cut"),
        ("Two fractional edges on a matte", 991, 603, "ramp faint random"),
        ("A guide overlay with sparse marks", 1280, 720, "opaque sparse"),
        ("HD noise over partially exposed film", 1280, 720, "random random"),
        ("Stack a mask, a veil and a cut-out", 720, 1280, "random inset half cut"),
        ("Five independent layers in a square crop", 625, 625, "random faint half dense ramp"),
        ("Full HD with uneven coverage", 1920, 1080, "opaque random"),
        ("Full HD composite with two soft edges", 1920, 1080, "random ramp random"),
    ]
    return [dict(id=f"P{i:02}",name=name,task=dict(op="over",width=w,height=h,
            layers=layout.split(),seed=119+i*1019)) for i,(name,w,h,layout) in enumerate(specs,1)]


def layers(task):
    """No decoding or artwork is part of the comparison. Deliver identical bytes."""
    w,h=task["width"],task["height"]
    for i,mask in enumerate(task["layers"]):
        period=min(w*h,65521)
        raw=bytearray(period*4)
        x=task["seed"]+137*i
        for j in range(period):
            x=(1664525*x+1013904223)&0xffffffff
            c=x>>24
            a={"zero":0,"opaque":255,"half":128,"cut":255*(c>127),
               "random":c,"ramp":(j+73)&255,"reverse":(182-j)&255,
               "inset":c,"faint":c%5,"dense":251+c%5,
               "sparse":190 if c==17 else 0}[mask]
            raw[4*j:4*j+4]=bytes([x&255,(x>>8)&255,(x>>16)&255,a])
        n,r=divmod(w*h,period)
        full=raw*n+raw[:r*4]
        if mask=="inset":
            ix=w//4
            for y in range(h):
                start=y*w*4+3
                if y<h//4 or y>=h-h//4:
                    full[start:start+w*4:4]=bytes(w)
                else:
                    full[start:start+ix*4:4]=bytes(ix)
                    full[start+(w-ix)*4:start+w*4:4]=bytes(ix)
        yield bytes(full)
