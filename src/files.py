"""Explicit local workspace paths. Inspect content in place, never copy linked media."""
import hashlib
import json
import os
from pathlib import Path, PureWindowsPath
import tempfile

from timeline import Failure, require, key, pairs


def local(root, name):
    """Relative paths only. Reject traversal, NT streams and pre-existing symlinks."""
    require(isinstance(name, str) and name and len(name) < 4096 and "\0" not in name,
            "LOCAL_PATH")
    windows = PureWindowsPath(name)
    parts = name.replace("\\", "/").split("/")
    require(not windows.drive and not windows.root and ":" not in name
            and all(p not in ("", ".", "..") and p == p.rstrip(" .") and
                    not PureWindowsPath(p).is_reserved() for p in parts), "LOCAL_PATH")
    p = root
    for part in parts:
        p = p / part
        require(not p.is_symlink() and not getattr(p, "is_junction", lambda: False)(),
                "LINKED_PATH")
    require(p.resolve().is_relative_to(root), "LOCAL_PATH")
    return p


def json_value(data):
    def bad_number(_):
        raise Failure("NONFINITE_JSON")
    def number(x):
        import math
        v = float(x)
        require(math.isfinite(v), "NONFINITE_JSON")
        return v
    return json.loads(data, object_pairs_hook=pairs, parse_constant=bad_number, parse_float=number)


def load(path, limit=16*1024*1024):
    require(path.is_file(), "INPUT_MISSING")
    with path.open("rb") as source:
        data = source.read(limit+1)
    require(len(data) <= limit, "DOCUMENT_TOO_LARGE", limit=limit)
    return json_value(data.decode("utf-8-sig"))


def create(path, data):
    """Create a complete file exclusively. Never truncate an existing user file."""
    require(not path.exists(), "OUTPUT_EXISTS")
    require(path.parent.is_dir(), "MISSING_PARENT_DIR")
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".cuegraph-",
                                     suffix=".tmp", delete=False) as tmp:
        name = Path(tmp.name)
        try:
            tmp.write(data)
            tmp.flush()
            os.fsync(tmp.fileno())
        except BaseException:
            tmp.close()
            name.unlink(missing_ok=True)
            raise
    try:
        if os.name == "nt":
            os.rename(name, path)  # On Windows rename fails if the destination exists.
        else:
            os.link(name, path)
    except FileExistsError:
        raise Failure("OUTPUT_EXISTS")
    finally:
        name.unlink(missing_ok=True)


def _identity(st):
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def fingerprint(path):
    require(path.is_file(), "INPUT_MISSING")
    initial_path = path.stat()
    with path.open("rb") as stream:
        before = os.fstat(stream.fileno())
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
        # Windows path and handle stat can report different ctime meanings.
        # Check ctime within each API and compare the common fields across APIs.
        require(_identity(before) == _identity(os.fstat(stream.fileno()))
                and _identity(initial_path) == _identity(path.stat())
                and _identity(initial_path)[:4] == _identity(before)[:4],
                "FILE_CHANGED_DURING_READ")
        return {"bytes": before.st_size, "sha256": digest}


def inventory(root, files):
    require(isinstance(files, list) and 1 <= len(files) <= 4096, "FILE_LIST")
    entries, seen = {}, set()
    for name in files:
        path = local(root, name)
        require(path not in seen, "DUPLICATE_ASSET")
        seen.add(path)
        entries[path.relative_to(root).as_posix()] = fingerprint(path)
    return {"format": "cg.assets/1", "files": entries, "revision": key(entries)}


def audit(root, manifest):
    require(isinstance(manifest, dict) and manifest.get("format") == "cg.assets/1"
            and isinstance(manifest.get("files"), dict)
            and 1 <= len(manifest["files"]) <= 4096, "MANIFEST_FORMAT")
    rows = manifest["files"]
    require(key(rows) == manifest.get("revision"), "MANIFEST_REVISION")
    total = 0
    issues = []
    seen = set()
    for name, expected in rows.items():
        path = local(root, name)
        require(path not in seen, "DUPLICATE_ASSET")
        seen.add(path)
        require(isinstance(expected, dict) and type(expected.get("bytes")) is int
                and expected["bytes"] >= 0 and isinstance(expected.get("sha256"), str)
                and len(expected["sha256"]) == 64, "MANIFEST_ENTRY")
        try:
            actual = fingerprint(path)
            total += actual["bytes"]
            if actual != expected:
                issues.append({"path": name, "code": "CONTENT_CHANGED"})
        except (Failure, OSError) as exc:
            issues.append({"path": name, "code": exc.record["code"] if isinstance(exc, Failure)
                           else "READ_FAILED"})
    result = {"ok": not issues, "op": "audit", "revision": manifest["revision"],
              "checked": len(rows), "bytes_read": total, "issues": issues}
    if issues:
        result["code"] = "ASSET_MISMATCH"
    return result
