r"""How much two bench readings of one duty differ in steady light.

``verify_tolerance`` reads one duty before and after a search. This counts, in the
published runs with a fixed lamp, how often two readings of the same duty 1.5 to 4 s
apart differ by more than a tolerance. It is single readings, near the tracked duty.

Usage::

    uv run python scripts/bench_noise.py \
        data/bench/two_panels_50R_20261226_{comparison,recall,replication}
"""

import json
import sys
from pathlib import Path

START_S = 5.0
# Fuzzy moves in steps far below this, so an exact match would drop all its runs.
SAME_DUTY = 1e-3
GAP_S = (1.5, 4.0)


def differences(samples: list[dict]) -> list[float]:
    """Relative power difference of each reading and the next one of the same duty."""
    power = [x["v"] * x["i"] for x in samples]
    floor = 0.1 * max(power)
    found = []
    for k in range(1, len(samples)):
        if samples[k]["t"] < START_S:
            continue
        for m in range(k + 1, len(samples)):
            gap = samples[m]["t"] - samples[k]["t"]
            if gap > GAP_S[1]:
                break
            # A reading belongs to the duty of the sample before it.
            if gap >= GAP_S[0] and abs(samples[m - 1]["d"] - samples[k - 1]["d"]) < SAME_DUTY:
                a, b = max(power[k], floor), max(power[m], floor)
                found.append(abs(a - b) / max(a, b))
                break
    return found


def main(folders: list[str]) -> None:
    found, runs = [], 0
    for folder in map(Path, folders):
        session = json.loads((folder / "session.json").read_text())
        items = {item["id"]: item for item in session["plan"]["items"]}
        for key, result in session["results"].items():
            path = folder / f"{result.get('run_id')}.json"
            if not path.exists() or items[key].get("lamp_profile"):
                continue
            new = differences(json.loads(path.read_text())["samples"])
            found += new
            runs += bool(new)
    print(f"{runs} runs, {len(found)} pairs of readings")
    for tolerance in (0.05, 0.1, 0.2):
        share = 100 * sum(x > tolerance for x in found) / len(found)
        print(f"differ by more than {tolerance:.0%}: {share:.2f} %")


if __name__ == "__main__":
    main(sys.argv[1:])
