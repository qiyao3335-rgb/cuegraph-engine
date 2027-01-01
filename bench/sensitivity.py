"""Two post-hoc questions about the archived runs. Neither changes Protocol 1."""
import csv
import json
from pathlib import Path
from statistics import median
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import score


def analyze(folder):
    official = score.results(folder)
    comparable = {row["id"]: row for row in official["cases"] if row["joint"]}
    totals = {"cg": 0, "ref": 0}
    changes = {}
    for group in score.GROUPS:
        path = folder / f"raw-{group}.csv"
        with path.open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                if row["trial"] == "warm":
                    continue
                name, side = row["case"], row["side"]
                amount = int(row["write_bytes"])
                if amount < 0:
                    raise ValueError("Invalid byte count")
                totals[side] += amount
                changes.setdefault(name, {"cg": [], "ref": []})[side].append(amount)
    if any(len(counts) != 6 for sides in changes.values() for counts in sides.values()):
        raise ValueError("Incomplete one-call measurements")
    if len(changes) != official["denominator"]:
        raise ValueError("Missing measurements")
    fewer = [name for name in comparable
             if median(changes[name]["cg"]) <= median(changes[name]["ref"])]
    half = [name for name, row in comparable.items()
            if all(2 * row[k]["cg"] <= row[k]["ref"]
                   for k in ("elapsed_ms", "cpu_cycles", "warm_ns"))]
    return dict(denominator=official["denominator"], one=official["total"]["one"],
                joint=len(comparable), joint_with_no_more_logical_writes=len(fewer),
                joint_with_half_time_and_cycles=len(half), logical_write_bytes=totals,
                one_call_byte_delta=totals["cg"] - totals["ref"])


if __name__ == "__main__":
    print(json.dumps(analyze(score.ROOT / "evidence"), indent=2))
