"""Exercise the actual archive after copying it away from the checkout."""
from hashlib import sha256
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
import zipfile

ROOT=Path(__file__).resolve().parents[1]


class Portable(unittest.TestCase):
    def setUp(self):
        td=TemporaryDirectory(prefix="cg test 本机 ")
        self.addCleanup(td.cleanup)
        self.tmp=Path(td.name)

    def call(self,name,rc=0):
        p=subprocess.run([sys.executable,"-I","-B",ROOT/"bundle.py",name],
                         cwd=self.tmp,capture_output=True,timeout=30)
        self.assertEqual(p.returncode,rc,p.stderr)
        return json.loads(p.stdout)

    def test_stable_contents_and_examples(self):
        first=self.call("first.zip")
        second=self.call("第二 个.zip")
        a=self.tmp/"first.zip"
        self.assertEqual(a.read_bytes(),(self.tmp/"第二 个.zip").read_bytes())
        self.assertEqual(first["sha256"],second["sha256"])
        self.assertEqual(first["sha256"],sha256(a.read_bytes()).hexdigest())
        with zipfile.ZipFile(a) as z:
            files=z.namelist()
            self.assertEqual(len(files),11)
            self.assertIn("cuegraph/references/review.md", files)
            self.assertIn("cuegraph/scripts/review.py", files)
            self.assertTrue(all(n.startswith("cuegraph/") and ".." not in n and
                                not n.endswith(".exe") for n in files))
            self.assertIsNone(z.testzip())
            z.extractall(self.tmp)
        skill=self.tmp/"cuegraph"
        expected=(skill/"SHA256SUMS.txt").read_text(encoding="utf8").splitlines()
        self.assertEqual(len(expected),10)
        for row in expected:
            h,name=row.split("  ")
            self.assertEqual(sha256((skill/name).read_bytes()).hexdigest(),h)
        for n in ("unreal/cuegraph_ue.py","blender/cuegraph_blender.py"):
            compile((skill/"integrations"/n).read_bytes(),n,"exec")
        cli=skill/"scripts/cuegraph.pyz"
        self.assertEqual(cli.stat().st_size,first["worker_bytes"])
        out=subprocess.check_output([sys.executable,"-I","-B",cli,"demo","shutter"],
                                    cwd=self.tmp,timeout=20)
        self.assertEqual(json.loads(out)["clock"]["sample"]["next"],1000)
        # The standalone script must find the packaged worker from another cwd.
        review = skill / "scripts/review.py"
        review_job = subprocess.run([sys.executable, "-I", "-B", review, "-"],
                                    input=b"{}", cwd=self.tmp, capture_output=True, timeout=10)
        self.assertEqual(review_job.returncode, 2, review_job.stderr)
        self.assertEqual(json.loads(review_job.stdout)["code"], "REVIEW_FIELDS")

    def test_output_is_exclusive_and_local(self):
        path=self.tmp/"keep.zip"
        path.write_bytes(b"keep")
        for name,code in (("keep.zip","OUTPUT_EXISTS"),("new.py","BUNDLE_EXTENSION"),
                          ("../out.zip","LOCAL_PATH"),("missing/out.zip","MISSING_PARENT_DIR")):
            self.assertEqual(self.call(name,2)["code"],code)
        self.assertEqual(path.read_bytes(),b"keep")
        self.assertEqual(list(self.tmp.iterdir()),[path])


if __name__=="__main__":
    unittest.main()
