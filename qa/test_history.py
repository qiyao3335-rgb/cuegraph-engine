"""Independent history tests. No persistent fixtures or external writes."""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from unittest import TestCase, main
from unittest.mock import patch
import errno
import os
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
import history
from timeline import Failure, Scene, key, read


class HistoryTests(TestCase):
    def setUp(self):
        work = tempfile.TemporaryDirectory(dir=ROOT / "qa")
        self.addCleanup(work.cleanup)
        self.path = Path(work.name) / "trial.cgh"
        self.pending = self.path.with_name(self.path.name + ".pending")
        self.doc = read(ROOT / "example/scene.json")
        self.initial = self.call("create", scene=self.doc)

    def call(self, op, **params):
        return history.run({"op": "history." + op, "path": self.path, **params})

    def append(self, parent=None, n="1f"):
        parent = self.initial if parent is None else parent
        return self.call("append", base_seq=parent["seq"], base=parent["revision"],
                         shift={"fall": n})

    def batch(self, *moves):
        return self.call("append_many", base_seq=0, base=self.initial["revision"],
                         shifts=list(moves))

    def fails(self, code, fn, *args, **kwargs):
        with self.assertRaises(Failure) as ex:
            fn(*args, **kwargs)
        self.assertEqual(ex.exception.record["code"], code)

    def test_initial_and_readback(self):
        self.assertEqual(self.initial, self.call("info"))
        self.assertEqual(self.initial["versions"], 1)
        self.assertEqual(self.initial["revision"], key(self.doc))
        self.assertEqual(self.call("get")["scene"], self.doc)
        self.assertEqual(self.path.stat().st_size, self.initial["bytes"])
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_append_matches_timeline(self):
        move = {"base": self.initial["revision"], "shift": {"fall": "12f"}}
        expected, plan = Scene(self.doc).apply(move)
        update = self.call("append", base_seq=0, **move)
        self.assertEqual(update["plan"], plan)
        self.assertEqual(update["seq"], 1)
        self.assertEqual(self.call("get")["scene"], expected.doc)
        self.assertEqual(self.call("get", seq=0)["scene"], self.doc)
        self.assertEqual(self.call("get", revision=expected.revision)["seq"], 1)
        self.assertEqual(self.call("info")["versions"], 2)
        self.assertFalse(self.pending.exists())

    def test_repeated_revision_cannot_reuse_old_base(self):
        first = self.append()
        third = self.append(self.append(first), "-1f")
        self.assertEqual(first["revision"], third["revision"])
        self.assertEqual(self.call("get", revision=first["revision"])["seq"], 3)
        self.assertEqual(self.call("get", seq=1, revision=third["revision"])["seq"], 1)
        saved = self.path.read_bytes()
        self.fails("STALE_REVISION", self.append, first)
        self.assertEqual(saved, self.path.read_bytes())

    def test_stale_or_missing_preconditions(self):
        shift = {"fall": "1f"}
        self.fails("HISTORY_FIELDS", self.call, "append", shift=shift, base_seq=0)
        self.fails("HISTORY_FIELDS", self.call, "append", shift=shift,
                   base=self.initial["revision"])
        self.fails("HISTORY_SEQ", self.call, "append", shift=shift, base_seq=False,
                   base=self.initial["revision"])
        self.fails("STALE_REVISION", self.call, "append", shift=shift, base_seq=0,
                   base="0" * 64)
        self.assertEqual(self.initial, self.call("info"))

    def test_precise_version_requests(self):
        self.append()
        self.fails("HISTORY_NOT_FOUND", self.call, "get", seq=2)
        self.fails("HISTORY_NOT_FOUND", self.call, "get", revision="0" * 64)
        self.fails("HISTORY_REVISION", self.call, "get", seq=1,
                   revision=self.initial["revision"])
        self.fails("HISTORY_REVISION", self.call, "get", revision="not-an-id")
        for bad in (None, -1, True, 0.0, "0"):
            self.fails("HISTORY_SEQ", self.call, "get", seq=bad)
        self.fails("HISTORY_FIELDS", self.call, "get", revision_id="old")

    def test_batch_keeps_intermediate_states(self):
        shifts = [{"fall": "1f"}, {"fall": "1/24"}, {"fall": "-2000samples"}]
        final = self.batch(*shifts)
        self.assertEqual(final["appended"], 3)
        self.assertEqual(final["versions"], 4)
        expected = Scene(self.doc)
        for seq, shift in enumerate(shifts, 1):
            expected, _ = expected.apply({"base": expected.revision, "shift": shift})
            self.assertEqual(expected.doc, self.call("get", seq=seq)["scene"])
        self.assertEqual(expected.revision, final["revision"])

    def test_bad_batch_rolls_back(self):
        saved = self.path.read_bytes()
        self.fails("HISTORY_BATCH", self.batch)
        self.fails("LOCKED", self.batch, {"fall": "1f"}, {"axe": "1f"})
        self.fails("OFF_GRID", self.batch, {"fall": "1f"}, {"fall": "1/25"})
        with patch.object(history, "_MAX_EDITS", 1):
            self.fails("HISTORY_LIMIT", self.batch, {"fall": "1f"}, {"fall": "1f"})
        self.assertEqual(self.path.read_bytes(), saved)
        self.assertFalse(self.pending.exists())

    def test_invalid_create_does_not_leave_a_file(self):
        target = self.path.with_name("new.cgh")
        self.fails("SCHEMA", self.call, "create", scene={}, path=target)
        self.assertFalse(target.exists())
        self.assertEqual(list(self.path.parent.iterdir()), [self.path])

    def test_never_replace_foreign_files(self):
        other = self.path.with_name("other.txt")
        other.write_bytes(b"unrelated")
        self.fails("HISTORY_EXISTS", self.call, "create", path=other, scene=self.doc)
        self.fails("HISTORY_FORMAT", self.call, "append", path=other, base_seq=0,
                   base=self.initial["revision"], shift={"fall": "1f"})
        self.assertEqual(other.read_bytes(), b"unrelated")
        self.fails("HISTORY_EXISTS", self.call, "create", scene=self.doc)
        self.fails("HISTORY_MISSING", self.call, "info", path=other.with_suffix(".missing"))

    def test_read_and_append_reject_corruption(self):
        self.append()
        original = self.path.read_bytes()
        broken_seal = original[:4] + bytes([original[4] ^ 1]) + original[5:]
        for damaged in (original[:-1], original + b"junk", broken_seal):
            self.path.write_bytes(damaged)
            self.fails("HISTORY_CORRUPT", self.call, "get", seq=0)
            self.fails("HISTORY_CORRUPT", self.append)
            self.assertEqual(self.path.read_bytes(), damaged)
            self.assertFalse(self.pending.exists())

    def test_foreign_pending_blocks_writes_and_survives(self):
        self.pending.write_bytes(b"someone else's work")
        self.fails("HISTORY_BUSY", self.append)
        self.assertEqual(self.call("info"), self.initial)
        self.assertEqual(self.pending.read_bytes(), b"someone else's work")

    def test_publication_failure_preserves_saved_data(self):
        original = self.path.read_bytes()
        for method in ("fsync", "replace"):
            with patch.object(history.os, method, side_effect=OSError(errno.ENOSPC, "full")):
                self.fails("HISTORY_IO", self.append)
            self.assertEqual(self.path.read_bytes(), original)
            self.assertFalse(self.pending.exists())
        self.assertEqual(self.append()["seq"], 1)

    def test_create_race_does_not_overwrite(self):
        other = self.path.with_name("raced.cgh")
        method = "rename" if os.name == "nt" else "link"
        publish = getattr(os, method)

        def somebody_first(source, destination):
            other.write_bytes(b"foreign")
            return publish(source, destination)

        with patch.object(history.os, method, somebody_first):
            self.fails("HISTORY_EXISTS", self.call, "create", scene=self.doc, path=other)
        self.assertEqual(other.read_bytes(), b"foreign")
        self.assertFalse(other.with_name(other.name + ".pending").exists())

    def test_concurrent_writers_commit_exactly_once(self):
        barrier = Barrier(2)

        def compete(shift):
            barrier.wait(timeout=10)
            try:
                return self.append(n=shift)["revision"]
            except Failure as exc:
                return exc.record["code"]

        with ThreadPoolExecutor(2) as pool:
            results = list(pool.map(compete, ("1f", "2f")))
        head = self.call("info")
        self.assertEqual(head["seq"], 1)
        self.assertEqual(results.count(head["revision"]), 1)
        self.assertTrue(set(results).intersection({"HISTORY_BUSY", "STALE_REVISION"}))
        self.assertFalse(self.pending.exists())

    def test_path_validation(self):
        for path in ("", "//server/never-contact/share", "../escape.cgh",
                     "note.cgh:extra", "bad\x00name", "trial.cgh/", self.pending, 42):
            self.fails("HISTORY_PATH", self.call, "get", path=path)
        self.fails("HISTORY_PATH", self.call, "info", path=self.path.parent)

    def test_directory_and_reserved_sibling_are_preserved(self):
        folder = self.path.with_name("folder.cgh")
        folder.mkdir()
        self.fails("HISTORY_EXISTS", self.call, "create", path=folder, scene=self.doc)
        self.fails("HISTORY_PATH", self.call, "append", path=folder, base_seq=0,
                   base=self.initial["revision"], shift={"fall": "1f"})
        self.assertTrue(folder.is_dir())
        self.pending.mkdir()
        self.fails("HISTORY_BUSY", self.append)
        self.assertTrue(self.pending.is_dir())
        self.assertEqual(self.initial, self.call("info"))

    def test_hardlink_alias_is_rejected(self):
        alias = self.path.with_name("alias.cgh")
        os.link(self.path, alias)
        original = self.path.read_bytes()
        self.fails("HISTORY_PATH", self.append)
        self.fails("HISTORY_PATH", self.call, "get", path=alias)
        self.assertEqual(original, alias.read_bytes())
        self.assertTrue(alias.samefile(self.path))

    def test_redirection_is_rejected_before_opening(self):
        # Creating symlinks can require elevated privileges on Windows. Inject
        # the metadata result, including for a parent of the target.
        for redirected in [self.path, self.path.parent]:
            with patch.object(Path, "is_symlink", lambda p: p == redirected):
                self.fails("HISTORY_PATH", self.append)
        if hasattr(Path, "is_junction"):
            with patch.object(Path, "is_junction", lambda p: p == self.path.parent):
                self.fails("HISTORY_PATH", self.append)
        self.assertEqual(self.call("info"), self.initial)

    def test_target_replaced_before_publication(self):
        backup = self.path.with_name("previous.cgh")
        original = self.path.read_bytes()
        sync = os.fsync

        def external_save(fd):
            sync(fd)
            self.path.rename(backup)
            self.path.write_bytes(b"other writer")

        with patch.object(history.os, "fsync", external_save):
            self.fails("HISTORY_CHANGED", self.append)
        self.assertEqual(self.path.read_bytes(), b"other writer")
        self.assertEqual(backup.read_bytes(), original)
        self.assertFalse(self.pending.exists())


if __name__ == "__main__":
    main()
