"""Independent PNG fixtures and integer and linear-light composition checks."""
import hashlib
import io
from pathlib import Path
import random
import struct
import sys
from tempfile import TemporaryDirectory
import unittest
import zlib

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"src"))
import engine
import png8

MAGIC = bytes.fromhex("89504e470d0a1a0a")


def chunk(k,b):
    return struct.pack(">I",len(b))+k+b+struct.pack(">I",zlib.crc32(k+b))


def make(w,h,raw=b"",ct=6,chunks=b"",parts=1,extra=b"",depth=8,interlace=0):
    head = struct.pack(">IIBBBBB",w,h,depth,ct,0,0,interlace)
    z = zlib.compress(raw) + extra
    body = b"".join(chunk(b"IDAT", z[i*len(z)//parts:(i+1)*len(z)//parts])
                    for i in range(parts))
    return MAGIC+chunk(b"IHDR",head)+chunks+body+chunk(b"IEND",b"")


def filtered(rows, stride, kind):
    prev, out = bytes(len(rows[0])), bytearray()
    for row in rows:
        out.append(kind)
        for i,ch in enumerate(row):
            a = row[i-stride] if i>=stride else 0
            b = prev[i]
            c = prev[i-stride] if i>=stride else 0
            paeth = min([a,b,c],key=lambda v:abs(v-(a+b-c)))
            out.append((ch-(0,a,b,(a+b)//2,paeth)[kind])%256)
        prev = row
    return out


def pixels(w,h,rgba):
    assert len(rgba)==w*h*4
    return make(w,h,b"".join(b"\0"+rgba[k:k+4*w] for k in range(0,len(rgba),4*w)))


class PNGs(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.files = ["a.png","字 样.png"]
        self.job = dict(op="over",layers=self.files,probe=[[0,0]])
        self.put(0,pixels(1,1,bytes([0,0,0,255])))
        self.put(1,pixels(1,1,bytes([255,255,255,128])))

    def put(self, i, data):
        (self.root/self.files[i]).write_bytes(data)

    def run_over(self,write=False,**kwargs):
        return engine.run({**self.job,**kwargs}, self.root,write=write)

    def test_stored_and_linear_light(self):
        a,b = self.run_over(),self.run_over(mode="linear-srgb")
        self.assertEqual(a["probe_rgba"],[[128,128,128,255]])
        self.assertEqual(b["probe_rgba"],[[188,188,188,255]])
        self.assertFalse(b["written"])
        self.assertEqual(len(list(self.root.iterdir())),2)

    def test_filters_rgb_rgba_fragmentation_and_stream_boundaries(self):
        r = random.Random(924)
        for stride,ct in ((3,2),(4,6)):
            raw = [r.randbytes(509*stride) for _ in range(36)]
            expected = raw if stride==4 else [b"".join(v[i:i+3]+b"\xff"
                          for i in range(0,len(v),3)) for v in raw]
            for k in range(5):
                with self.subTest(ct=ct,kind=k):
                    fp = io.BytesIO(make(509,36,filtered(raw,stride,k),ct,parts=1+k*3))
                    self.assertEqual(list(png8.rows(fp,*png8.header(fp))),expected)

    def test_crop_shift_opacity_probe_order(self):
        base = bytes([1,2,3,255])*12
        sticker = bytes([240,10,54,255,0,255,0,255,15,15,15,255,255,255,255,255])
        self.put(0,pixels(4,3,base))
        self.put(1,pixels(2,2,sticker))
        job = dict(layers=[self.files[0],{"src":self.files[1],"at":[-1,-1]},
                           {"src":self.files[1],"at":[3,2],"opacity8":128}],
                   probe=[[3,2],[1,0],[0,0],[2,2],[3,2]])
        res = self.run_over(**job)
        self.assertEqual(res["probe_rgba"],[[121,6,29,255],[1,2,3,255],[255]*4,[1,2,3,255],
                                           [121,6,29,255]])
        for mode in ("linear-srgb","stored"):
            self.assertEqual(self.run_over(layers=[self.files[0],dict(src=self.files[1],
                at=[10,-20])],mode=mode)["rgba_sha256"],hashlib.sha256(base).hexdigest())

    def test_hidden_rgb_transparency_tie_and_linear_stack(self):
        self.put(0,pixels(2,1,bytes([9,8,7,0,0,255,98,34])))
        self.put(1,pixels(2,1,bytes([1,2,3,0,1,254,101,30])))
        self.assertEqual(self.run_over(probe=[[0,0],[1,0]])["probe_rgba"],
                         [[9,8,7,0],[1,255,100,60]])
        self.assertEqual(self.run_over(mode="linear-srgb")["probe_rgba"],[[9,8,7,0]])
        self.put(0,pixels(1,1,bytes([255,0,0,64])))
        self.put(1,pixels(1,1,bytes([0,255,0,128])))
        layers = [*self.files,self.files[1]]
        w = [64/255*(127/255)**2, 128/255*(1+127/255)]
        expected = [round((1.055*(v/sum(w))**(1/2.4)-0.055)*255) for v in w]
        self.assertEqual(self.run_over(layers=layers,mode="linear-srgb")["probe_rgba"],
                         [[*expected,0,round(255*sum(w))]])

    def test_readback_permissions_and_nonreplacement(self):
        self.assertEqual(self.run_over(out="a2.png")["code"], "WRITE_DISABLED")
        self.assertEqual(self.run_over(write=True,out="a.png")["code"], "OUTPUT_EXISTS")
        self.assertEqual(self.run_over(write=True,out="../x.png")["code"], "LOCAL_PATH")
        result = self.run_over(write=True,out="新图.png")
        data = (self.root/"新图.png").read_bytes()
        self.assertTrue(result["written"])
        self.assertEqual(hashlib.sha256(data).hexdigest(),result["png_sha256"])
        self.assertEqual(result["rgba_sha256"],self.run_over()["rgba_sha256"])
        buf = io.BytesIO(data)
        self.assertEqual(list(png8.rows(buf,*png8.header(buf))),[bytes((128,128,128,255))])
        self.assertEqual(self.run_over(write=True,out="新图.png")["code"], "OUTPUT_EXISTS")
        self.assertEqual((self.root/"新图.png").read_bytes(),data)
        response = engine.run(dict(op="batch",jobs=[dict(self.job,out="batch.png")]),
                              self.root,write=True)
        self.assertEqual(response["results"][0]["code"],"WRITE_DISABLED")
        self.assertFalse((self.root/"batch.png").exists())

    def test_unsupported_or_damaged_png_rejected_even_if_fully_clipped(self):
        raw = bytes(5)
        good = make(1,1,raw)
        invalid = [good[:-1], good+b"extra", good[:-1]+b"a", good[:42]+b"x"+good[43:],
                   make(1,1,bytes(4)), make(1,1,bytes(6)), make(1,1,bytes(10)),
                   make(1,1,b"\x05"+bytes(4)),make(1,1,raw,extra=zlib.compress(raw)),
                   make(1,1,raw,depth=16), make(1,1,raw,ct=3), make(1,1,raw,interlace=1),
                   make(1,1,raw,chunks=chunk(b"gAMA",struct.pack(">I",100000))),
                   make(1,1,raw,chunks=chunk(b"iCCP",b"a")),make(1,1,raw,chunks=chunk(b"acTL",b"")),
                   make(1,1,raw,chunks=chunk(b"tRNS",b"")),make(1,1,raw,chunks=chunk(b"ABCD",b"")),
                   make(16384,16384,b""),make(0,1,b""),make(1,1,bytes(2000000))]
        for i,data in enumerate(invalid):
            with self.subTest(i=i):
                self.put(1,data)
                result = self.run_over(write=True,out="no.png",
                    layers=[self.files[0],dict(src=self.files[1],at=[500,500])])
                self.assertFalse(result["ok"])
                self.assertTrue(result["code"].startswith("PNG_"),result)
                self.assertFalse((self.root/"no.png").exists())

    def test_limits_and_field_validation(self):
        for args in [dict(layers=["a.png"]),dict(layers=self.files*9),dict(probe=[[0,True]]),
                     dict(probe=[[0,1]]),dict(probe=[[0,0]]*65),dict(mode="foo"),dict(size=[1,1]),
                     dict(layers=["a.png",{"src":"a.png","opacity8":-1}]),
                     dict(layers=["a.png",{"src":"a.png","at":[0,0.5]}])]:
            self.assertFalse(self.run_over(**args)["ok"],args)


if __name__ == "__main__":
    unittest.main()
