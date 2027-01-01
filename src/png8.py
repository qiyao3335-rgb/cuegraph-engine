"""Streaming, bounded RGB8/RGBA8 PNG subset for small headless edits."""
import struct
import zlib
from timeline import Failure, require

MAGIC = b"\x89PNG\r\n\x1a\n"
MAX_FILE = 48 * 1024 * 1024
MAX_PIXELS = 8388608
CHROMA = struct.pack(">8I",31270,32900,64000,33000,30000,60000,15000,6000)


def _read(fp, n):
    data = fp.read(n)
    require(len(data) == n, "PNG_TRUNCATED")
    return data


def header(fp):
    require(_read(fp, 8) == MAGIC, "PNG_SIGNATURE")
    require(_read(fp, 8) == b"\0\0\0\rIHDR", "PNG_HEADER")
    data = _read(fp, 13)
    require(_read(fp, 4) == struct.pack(">I",zlib.crc32(b"IHDR"+data)), "PNG_CRC")
    w,h,depth,ct,comp,filt,interlace = struct.unpack(">IIBBBBB", data)
    require(0 < w <= 16384 and 0 < h <= 16384 and w*h <= MAX_PIXELS, "PNG_SIZE")
    require(depth == 8 and ct in (2,6) and comp == filt == interlace == 0, "PNG_FORMAT")
    return w,h,3 if ct == 2 else 4


def _blocks(fp):
    used, phase, seen = 33, 0, set()
    for _ in range(65536):
        n, tag = struct.unpack(">I4s", _read(fp, 8))
        used += 12 + n
        require(used <= MAX_FILE, "PNG_TOO_LARGE")
        require(tag.isalpha() and not tag[2] & 32, "PNG_CHUNK")
        if tag == b"IDAT":
            require(phase != 2, "PNG_DATA_ORDER")
            phase = 1
        elif tag == b"IEND":
            require(phase and not n, "PNG_END")
        else:
            if phase == 1:
                phase = 2
            # Reject unsupported pixel meanings, animation and orientation.
            require(tag[0] & 32 and tag not in (b"tRNS",b"acTL",b"fcTL",b"fdAT",
                    b"iCCP",b"cICP",b"mDCV",b"cLLI",b"eXIf"), "PNG_FEATURE", chunk=tag.decode())
            if tag in (b"sRGB",b"gAMA",b"cHRM"):
                require(phase == 0 and tag not in seen, "PNG_COLOUR")
                seen.add(tag)
                require(n == {b"sRGB":1,b"gAMA":4,b"cHRM":32}[tag], "PNG_COLOUR")
        crc = zlib.crc32(tag)
        while n:
            data = _read(fp, min(n, 65536))
            n -= len(data)
            crc = zlib.crc32(data, crc)
            if tag == b"IDAT":
                yield data
            elif tag == b"sRGB":
                require(data[0] < 4, "PNG_COLOUR")
            elif tag == b"gAMA":
                require(data == struct.pack(">I",45455), "PNG_COLOUR")
            elif tag == b"cHRM":
                require(data == CHROMA, "PNG_COLOUR")
        require(_read(fp, 4) == struct.pack(">I", crc), "PNG_CRC")
        if tag == b"IEND":
            require(not fp.read(1), "PNG_TRAILING")
            return
    raise Failure("PNG_CHUNK_LIMIT")


def _unfilter(kind, row, prev, stride):
    require(0 <= kind <= 4, "PNG_FILTER")
    if not kind:
        return
    if kind == 1:
        for i in range(stride, len(row)):
            row[i] = (row[i] + row[i-stride]) & 255
        return
    if kind == 2:
        for i,b in enumerate(prev):
            row[i] = (row[i] + b) & 255
        return
    for i,b in enumerate(prev):
        a = row[i-stride] if i >= stride else 0
        if kind == 3:
            pred = (a+b) >> 1
        else:
            c = prev[i-stride] if i >= stride else 0
            pa,pb,pc = abs(b-c),abs(a-c),abs(a+b-2*c)
            pred = a if pa <= pb and pa <= pc else (b if pb <= pc else c)
        row[i] = (row[i] + pred) & 255


def rows(fp, w, h, stride):
    """Consume fully, including the final iterator step, before publishing."""
    size = w * stride
    buf, prev = bytearray(), bytearray(size)
    z, count = zlib.decompressobj(), 0
    try:
        for data in _blocks(fp):
            while data:
                buf.extend(z.decompress(data, 65536))
                require(not z.unused_data, "PNG_EXTRA_STREAM")
                data = z.unconsumed_tail
                pos = 0
                while len(buf) - pos >= size + 1:
                    count += 1
                    require(count <= h, "PNG_EXTRA_ROWS")
                    prev_row = buf[pos+1:pos+1+size]
                    _unfilter(buf[pos], prev_row, prev, stride)
                    pos += size + 1
                    prev = prev_row
                    if stride == 4:
                        # Retain the original bytes for the next scanline.
                        yield bytearray(prev)
                    else:
                        rgba = bytearray(b"\xff") * (w*4)
                        for c in range(3):
                            rgba[c::4] = prev[c::3]
                        yield rgba
                del buf[:pos]
    except zlib.error:
        raise Failure("PNG_DEFLATE") from None
    require(z.eof and not buf and count == h, "PNG_ROW_COUNT")


def _chunk(tag, data):
    crc = zlib.crc32(data,zlib.crc32(tag))
    return struct.pack(">I",len(data)) + tag + data + struct.pack(">I",crc)


def encode(w, h, scanlines):
    """Write only display pixels and an sRGB declaration. Drop ancillary text."""
    out = bytearray(MAGIC)
    out += _chunk(b"IHDR",struct.pack(">IIBBBBB",w,h,8,6,0,0,0))
    out += _chunk(b"sRGB", b"\0")
    z, count = zlib.compressobj(6), 0
    for row in scanlines:
        count += 1
        require(len(row) == 4*w, "PNG_ROW_LENGTH")
        data = z.compress(b"\0"+row)
        if data:
            out += _chunk(b"IDAT", data)
    require(count == h, "PNG_ROW_COUNT")
    out += _chunk(b"IDAT", z.flush())
    out += _chunk(b"IEND", b"")
    return out
