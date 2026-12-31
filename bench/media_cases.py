"""Twenty isolated timing jobs. All sources are generated locally. No music or footage."""


def cases():
    rows = []
    for name,count,first,step,span,ms,layout in [
        ("Retime a single title",1,0,2200,1200,500,"plain"),
        ("One millisecond across a second",2,999,2000,777,1,"crlf"),
        ("Cue at a minute carry",3,59950,1800,1170,50,"bom"),
        ("Advance the lead-in exactly to zero",4,1250,3000,1900,-1250,"plain"),
        ("Cut across an hour boundary",6,3598980,2450,789,1020,"crlf"),
        ("Keep bilingual two-line text",32,104,2773,1931,375,"dual"),
        ("Move a rapid interjection track",128,750,184,90,-125,"dual"),
        ("Retain overlapping captions",52,1900,982,1201,42,"bom"),
        ("Advance an episode track",720,3100,3000,2250,-2500,"crlf"),
        ("Shift a long transcript",3600,0,1789,1345,2000,"dual"),
    ]:
        rows.append(dict(name=name,task=dict(op="srt",count=count,first=first,step=step,
                                            span=span,ticks=ms,layout=layout)))
    for name,rate,frames,ch,bits,ticks,mode,boundary in [
        ("One-frame delay at 24 fps",48000,48000,2,16,2000,"resize","both"),
        ("Sample-accurate stereo pre-roll",44100,35280,2,16,-221,"resize","tail"),
        ("Pad unsigned mono with its digital midpoint",8000,31999,1,8,137,"fixed","head"),
        ("Stop an interleaved stem at a fixed cut",48000,96000,2,24,4800,"fixed","head"),
        ("Advance multichannel effects and fill the tail",48000,90001,6,24,-2002,"fixed","tail"),
        ("Maintain 32-bit integer precision",96000,192000,2,32,48000,"resize","both"),
        ("Advance by one sample",22050,44100,1,16,-1,"fixed","tail"),
        ("Positive shift longer than the input",16000,8000,1,16,10000,"resize","both"),
        ("One exact NTSC five-frame unit",48000,480000,2,16,8008,"resize","both"),
        ("Move an extended dialogue stem without copying a project",48000,4320000,2,16,24000,"resize","both"),
    ]:
        rows.append(dict(name=name,task=dict(op="wav",hz=rate,frames=frames,channels=ch,bits=bits,
                                            ticks=ticks,mode=mode,boundary=boundary)))
    return [dict(id="T%02d"%(n+1),**row) for n,row in enumerate(rows)]


def subtitle(task):
    def stamp(ms):
        s, msec = divmod(ms,1000)
        minute, sec = divmod(s,60)
        return f"{minute//60:02}:{minute%60:02}:{sec:02},{msec:03}"
    layout=task["layout"]
    br="\r\n" if layout in ("crlf","bom") else "\n"
    result=bytearray(b"\xef\xbb\xbf" if layout=="bom" else b"")
    for n in range(task["count"]):
        start=task["first"]+n*task["step"]
        end=start+task["span"]
        caption=f"Cue {n+1}."
        if layout=="dual":
            caption += br+f"第 {n+1} 条，检查换行。"
        result.extend(br.join([str(n+1),f"{stamp(start)} --> {stamp(end)}",caption,"",""]).encode())
    return bytes(result)


def impulses(task):
    """Distinct, non-musical marker samples plus boundary sentinels."""
    import io
    import wave
    frames,channels,width=task["frames"],task["channels"],task["bits"]//8
    block=channels*width
    raw=bytearray(b"\x80" if width==1 else b"\0")*(block*frames)
    a=max(0,-task["ticks"])
    z=frames-(max(0,task["ticks"]) if task["mode"]=="fixed" else 0)
    for i in range(81):
        for channel in range(channels):
            j=a+((i*1193+channel*311+i*i*19)%(z-a))
            if i==0: j=a
            if i==80: j=z-1
            k=j*block+channel*width
            value=1+(i*713+channel*9307+7)%((1<<(width*8-1))-1)
            if (i+channel)%2: value=-value
            if width==1: value+=128
            raw[k:k+width]=value.to_bytes(width,"little",signed=width>1)
    f=io.BytesIO()
    with wave.open(f,"wb") as w:
        w.setparams((channels,width,task["hz"],0,"NONE","not compressed"))
        w.writeframes(raw)
    return f.getvalue()
