"""No-overwrite and local-path contract of the Windows native file entry point."""
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest


BIN = Path(__file__).resolve().parents[1] / "bin" / "cuegraph-fast.exe"
RAW = "1\r\n00:00:01,010 --> 00:00:02,003\r\n风🌫\r\n".encode("utf8")


@unittest.skipUnless(os.name == "nt" and BIN.is_file(), "Windows CLI required")
class Workspace(unittest.TestCase):
    def setUp(self):
        t = TemporaryDirectory(prefix="cg-local-")
        self.addCleanup(t.cleanup)
        self.folder = Path(t.name)
        self.base = self.folder / "稿 子"
        self.base.mkdir()
        (self.base / "字幕").mkdir()
        (self.base / "字幕/in.srt").write_bytes(RAW)
        (self.folder / "other.srt").write_bytes(RAW)

    def call(self, src, dst, offset="1", ok=False):
        run = subprocess.run([str(BIN),"srt",src,dst,offset],cwd=self.base,
                             capture_output=True,stdin=subprocess.DEVNULL,
                             creationflags=subprocess.CREATE_NO_WINDOW,timeout=10)
        result = json.loads(run.stdout)
        self.assertEqual(result["ok"],ok)
        self.assertEqual(run.returncode,0 if ok else 2)
        self.assertEqual((self.base / "字幕/in.srt").read_bytes(), RAW)
        self.assertFalse(list(self.folder.rglob("*.part")))
        return result

    def test_unicode(self):
        self.call("字幕/in.srt","字幕/新 字号🌫.srt","+11",True)
        self.assertEqual((self.base / "字幕/新 字号🌫.srt").read_bytes(),
                         RAW.replace(b"01,010",b"01,021").replace(b"02,003",b"02,014"))

    def test_paths_and_unchanged_original(self):
        for value in ("../other.srt",r"字幕\..\in.srt","AUX.srt","CON.srt",
                      "字幕/in.srt:more.srt", str(self.folder / "other.srt"),
                      "字幕/in.wav","*/*srt","./new.srt"):
            with self.subTest(value=value):
                self.assertEqual(self.call(value, "copy.srt")["code"], "LOCAL_PATH")
                self.assertEqual(self.call("字幕/in.srt", value)["code"], "LOCAL_PATH")
        self.assertFalse((self.base/"copy.srt").exists())
        self.assertEqual((self.folder/"other.srt").read_bytes(), RAW)

    def test_exclusive_publish(self):
        children = []
        with open(os.devnull,"wb") as nul:
            for i in range(3):
                children.append(subprocess.Popen([str(BIN),"srt","字幕/in.srt","字幕/new.srt",str(1+i)],
                                                  cwd=self.base, stdout=subprocess.PIPE,stderr=nul,
                                                  creationflags=subprocess.CREATE_NO_WINDOW))
            try:
                replies=[json.loads(p.communicate(timeout=10)[0]) for p in children]
            finally:
                for p in children:
                    if p.returncode is None:
                        p.kill()
                        p.wait()
        winners=[x for x in replies if x["ok"]]
        self.assertEqual(len(winners),1)
        delta=winners[0]["measured_ticks"]
        expected=RAW.replace(b"01,010",("01,%03d"%(10+delta)).encode()).replace(
                             b"02,003",("02,%03d"%(3+delta)).encode())
        self.assertEqual((self.base/"字幕/new.srt").read_bytes(),expected)
        self.assertFalse(list(self.folder.rglob("*.part")))
