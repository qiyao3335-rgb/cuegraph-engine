"""Compact local history. One initial scene, then ordered shift maps.

The public entry point is run(job). Each read replays the full chain before
returning any version. Repeated content has the same revision but a distinct
sequence number. An append needs both as its precondition.

CGH1 stores the compressed JSON pair [initial, shifts] and a checksum over
the compressed bytes and all replayed revision IDs. This detects accidental
damage or changed replay semantics. It cannot authenticate the author.

A sibling .pending file exclusively reserves the path for cooperating writers.
Successful saves leave only the history. A hard interruption can strand a
.pending file. Readers still use the last committed file. Check for active
writers and inspect that file before manually moving it out of the way.
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import stat
import zlib

from timeline import Failure, Scene, key, pairs, require


_MAGIC = b"CGH1"
_DIGEST = hashlib.sha256().digest_size
_MAX_RAW = 32 * 1024 * 1024
_MAX_FILE = _MAX_RAW + 65536
_MAX_EDITS = 4096
_FIELDS = {
    "history.create": {"scene"},
    "history.append": {"base_seq", "base", "shift"},
    "history.append_many": {"base_seq", "base", "shifts"},
    "history.get": {"seq", "revision"},
    "history.info": set(),
}


def _local_path(raw):
    require(isinstance(raw, (str, os.PathLike)), "HISTORY_PATH")
    name = os.fspath(raw)
    require(isinstance(name, str) and name and "\x00" not in name
            and not name.replace("\\", "/").startswith("//")
            and ":" not in os.path.splitdrive(name)[1], "HISTORY_PATH")
    path = Path(name)
    require(path.name and ".." not in path.parts and not path.is_reserved()
            and not name.endswith(("/", "\\")) and (not path.drive or path.root)
            and not path.name.casefold().endswith(".pending"),
            "HISTORY_PATH")
    if os.name == "nt":
        require(all(p == p.rstrip(". ") for p in path.parts), "HISTORY_PATH")
    # Reject redirected targets and ancestors before opening any files.
    for p in (*reversed(path.parents), path):
        require(not p.is_symlink() and not getattr(p, "is_junction", lambda: False)(),
                "HISTORY_PATH")
    return path


def _stamp(st):
    return st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_nlink


def _read(path):
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "HISTORY_PATH")
    with path.open("rb") as stream:
        st = os.fstat(stream.fileno())
        require(_stamp(st) == _stamp(before), "HISTORY_CHANGED")
        require(stream.read(len(_MAGIC)) == _MAGIC, "HISTORY_FORMAT")
        require(st.st_size <= _MAX_FILE, "HISTORY_LIMIT")
        seal = stream.read(_DIGEST)
        body = stream.read(st.st_size + 1)
        require(_stamp(st) == _stamp(os.fstat(stream.fileno())), "HISTORY_CHANGED")
    require(len(_MAGIC) + len(seal) + len(body) == st.st_size
            and len(seal) == _DIGEST and body, "HISTORY_CORRUPT")
    return seal, body, _stamp(st)


def _checksum(body, revisions):
    # One digest covers both the wire representation and every replay result.
    digest = hashlib.sha256(body)
    digest.update(bytes.fromhex(key(revisions)))
    return digest.digest()


def _pack(doc, shifts, revisions):
    raw = json.dumps([doc, shifts], ensure_ascii=False, allow_nan=False,
                     separators=(",", ":")).encode("utf-8")
    require(len(raw) <= _MAX_RAW and len(shifts) <= _MAX_EDITS, "HISTORY_LIMIT")
    body = zlib.compress(raw, level=9)
    return _MAGIC + _checksum(body, revisions) + body


def _replay(seal, body, seq=None, revision=None):
    try:
        decoder = zlib.decompressobj()
        raw = decoder.decompress(body, _MAX_RAW + 1)
        require(len(raw) <= _MAX_RAW and decoder.eof and not decoder.unused_data,
                "HISTORY_CORRUPT")
        data = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs)
        require(type(data) is list and len(data) == 2, "HISTORY_CORRUPT")
        doc, shifts = data
        require(type(shifts) is list and len(shifts) <= _MAX_EDITS, "HISTORY_CORRUPT")
        current = Scene(doc)
        revisions = []
        selected = None
        for i in range(len(shifts) + 1):
            if i:
                current, _ = current.apply({"base": current.revision, "shift": shifts[i - 1]})
            revisions.append(current.revision)
            if seq == i or (seq is None and current.revision == revision):
                selected = i, current
        require(_checksum(body, revisions) == seal, "HISTORY_CORRUPT")
    except (ValueError, TypeError, KeyError, IndexError, AttributeError,
            ArithmeticError, RecursionError, zlib.error) as exc:
        # Never include a damaged file's input values in an error response.
        raise Failure("HISTORY_CORRUPT") from exc
    if seq is None and revision is None:
        selected = len(shifts), current
    require(selected is not None, "HISTORY_NOT_FOUND")
    index, scene = selected
    require(revision is None or scene.revision == revision, "HISTORY_REVISION", seq=index)
    return doc, shifts, revisions, index, scene


@contextmanager
def _writer(path):
    # A single exclusive staging file is also the writer reservation. The
    # existence of an unrelated .pending must never authorize removing it.
    pending = path.with_name(path.name + ".pending")
    try:
        fd = os.open(pending, os.O_CREAT | os.O_WRONLY | os.O_EXCL |
                     getattr(os, "O_BINARY", 0), 0o600)
    except OSError as exc:
        # On Windows an existing directory may produce PermissionError.
        if isinstance(exc, FileExistsError) or os.path.lexists(pending):
            raise Failure("HISTORY_BUSY") from exc
        raise
    committed = False
    identity = os.fstat(fd)

    def publish(data, previous):
        nonlocal committed, fd
        with os.fdopen(fd, "wb") as stream:
            fd = None
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        staged = pending.lstat()
        require(os.path.samestat(identity, staged) and staged.st_nlink == 1 and
                staged.st_size == len(data), "HISTORY_BUSY")
        if previous is None:
            # Windows rename and POSIX link both refuse to overwrite.
            try:
                if os.name == "nt":
                    os.rename(pending, path)
                    committed = True
                else:
                    os.link(pending, path)
            except FileExistsError as exc:
                raise Failure("HISTORY_EXISTS") from exc
        else:
            require(_stamp(path.lstat()) == previous and previous[-1] == 1,
                    "HISTORY_CHANGED")
            os.replace(pending, path)
            # Once the name is released, a new writer may already own it.
            committed = True

    try:
        yield publish
    finally:
        if fd is not None:
            os.close(fd)
        if not committed:
            try:
                if os.path.samestat(identity, pending.lstat()):
                    pending.unlink()
            except FileNotFoundError:
                pass


def _result(index, scene, byte_count, total):
    return {"ok": True, "seq": index, "revision": scene.revision,
            "bytes": byte_count, "versions": total}


def _run(job):
    require(type(job) is dict, "HISTORY_JOB")
    op = job.get("op")
    require(isinstance(op, str) and op in _FIELDS, "HISTORY_OP")
    allowed = _FIELDS[op] | {"op", "path"}
    require(set(job) <= allowed and (op == "history.get" or set(job) == allowed),
            "HISTORY_FIELDS")
    path = _local_path(job.get("path"))

    if op == "history.create":
        require(not path.exists(), "HISTORY_EXISTS")
        scene = Scene(job["scene"])
        data = _pack(scene.doc, [], [scene.revision])
        with _writer(path) as publish:
            publish(data, None)
        return _result(0, scene, len(data), 1)

    if op in ("history.append", "history.append_many"):
        require(type(job["base_seq"]) is int and job["base_seq"] >= 0, "HISTORY_SEQ")
        batch = [job["shift"]] if op == "history.append" else job["shifts"]
        require(type(batch) is list and batch, "HISTORY_BATCH")
        with _writer(path) as publish:
            seal, body, stamp = _read(path)
            doc, shifts, revisions, index, scene = _replay(seal, body)
            require(index == job["base_seq"] and scene.revision == job["base"],
                    "STALE_REVISION", seq=index, current=scene.revision)
            require(index + len(batch) <= _MAX_EDITS, "HISTORY_LIMIT")
            # One replay and one replacement even for a batch. The intermediate
            # scenes remain addressable. Only the final state is published.
            for shift in batch:
                scene, plan = scene.apply({"base": scene.revision, "shift": shift})
                shifts.append(shift)
                revisions.append(scene.revision)
            data = _pack(doc, shifts, revisions)
            publish(data, stamp)
        result = _result(len(shifts), scene, len(data), len(revisions))
        if op == "history.append":
            result["plan"] = plan
        else:
            result["appended"] = len(batch)
        return result

    if "seq" in job:
        require(type(job["seq"]) is int and job["seq"] >= 0, "HISTORY_SEQ")
    if "revision" in job:
        rev = job["revision"]
        require(isinstance(rev, str) and len(rev) == 64 and
                all(c in "0123456789abcdef" for c in rev), "HISTORY_REVISION")
    seal, body, stamp = _read(path)
    _, shifts, _, index, scene = _replay(seal, body, job.get("seq"), job.get("revision"))
    result = _result(index, scene, stamp[2], len(shifts) + 1)
    if op == "history.get":
        result["scene"] = scene.doc
    return result


def run(job: dict) -> dict:
    """Run create, append, append_many, get or info. Fail with timeline.Failure."""
    try:
        return _run(job)
    except Failure:
        raise
    except FileNotFoundError as exc:
        raise Failure("HISTORY_MISSING") from exc
    except OSError as exc:
        raise Failure("HISTORY_IO", errno=exc.errno) from exc
    except (ValueError, TypeError, KeyError, IndexError, AttributeError,
            ArithmeticError, RecursionError) as exc:
        raise Failure("HISTORY_INPUT") from exc
