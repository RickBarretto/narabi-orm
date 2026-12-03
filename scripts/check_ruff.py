"""Check Ruff diagnostics against the repository's existing lint debt."""

import argparse
import json
import re
import subprocess
from bisect import bisect_left
from collections import defaultdict
from hashlib import sha256
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "scripts" / "ruff-baseline.jsonl"
COMPLEXITY = re.compile(r"(.+) \((\d+) > \d+\)")


def baseline_entry(diagnostic, source_by_path):
    path = Path(diagnostic["filename"])
    if path not in source_by_path:
        source_by_path[path] = path.read_text(encoding="utf-8").splitlines()
    start = diagnostic["location"]["row"]
    end = diagnostic["end_location"]["row"]
    source = "\n".join(source_by_path[path][start - 1 : end])
    fingerprint = sha256(source.encode("utf-8")).hexdigest()[:16]

    code = diagnostic["code"]
    message = diagnostic["message"]
    score = 0
    if code == "C901":
        match = COMPLEXITY.fullmatch(message)
        if match is None:
            raise ValueError(f"Unexpected Ruff complexity diagnostic: {message}")
        message, score_text = match.groups()
        score = int(score_text)
    return (path.relative_to(ROOT).as_posix(), code, message, fingerprint, score)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--write-baseline", action="store_true", help="Record current diagnostics")
    args = parser.parse_args()

    result = subprocess.run(
        ["ruff", "check", "--output-format", "json"],
        cwd=ROOT,
        stdout=subprocess.PIPE,
        check=False,
    )
    if result.returncode not in (0, 1):
        return result.returncode

    source_by_path = {}
    diagnostics = json.loads(result.stdout)
    entries = [baseline_entry(diagnostic, source_by_path) for diagnostic in diagnostics]
    if args.write_baseline:
        BASELINE.write_text(
            "".join(f"{json.dumps(entry)}\n" for entry in sorted(entries)),
            encoding="utf-8",
        )
        print(f"Recorded {len(entries)} Ruff diagnostics in {BASELINE.relative_to(ROOT)}.")
        return 0

    allowances = defaultdict(list)
    for line in BASELINE.read_text(encoding="utf-8").splitlines():
        *key, score = json.loads(line)
        allowances[tuple(key)].append(score)
    for scores in allowances.values():
        scores.sort()

    regressions = 0
    for entry, diagnostic in zip(entries, diagnostics, strict=True):
        path, code, _, _, score = entry
        scores = allowances[entry[:-1]]
        index = bisect_left(scores, score)
        if index < len(scores):
            scores.pop(index)
            continue
        row = diagnostic["location"]["row"]
        column = diagnostic["location"]["column"]
        print(f"{path}:{row}:{column}: {code} {diagnostic['message']}")
        regressions += 1

    if regressions:
        print(f"Ruff found {regressions} new or worsened diagnostics.")
        return 1
    print(f"Ruff found no regressions across {len(entries)} existing diagnostics.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
