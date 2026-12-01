#!/usr/bin/env python3
"""Summarizes a run's JUnit XML as Markdown, and is the pipeline's quality gate.

    python3 scripts/results-summary.py [reports/junit.xml]

Prints totals, a table per area and the cases that need attention: unexpected failures, known API
differences (strict xfail, docs/FINDINGS.md), a known difference that now passes (XPASS: remove its
known_issue mark), and the cases skipped on purpose. In GitHub Actions the Markdown also goes to the
job summary.

Exit code: 1 when a test failed or errored (an XPASS(strict) is a failure), 2 when nothing ran, else 0.
"""

from __future__ import annotations

import collections
import os
import re
import sys
import xml.etree.ElementTree as ET
from pathlib import Path

ICON = {"passed": "✅", "failed": "❌", "known": "🟡", "skipped": "⏭️"}


def area_of(classname: str) -> str:
    parts = classname.split(".")
    return parts[1] if len(parts) > 1 and parts[0] == "tests" else "(other)"


def main(path: str) -> int:
    if not Path(path).is_file():
        print(f"No results at {path}. Did the tests run?")
        return 2
    cases = list(ET.parse(path).getroot().iter("testcase"))
    if not cases:
        print(f"{path} has no test cases. Did the tests run?")
        return 2

    totals: collections.Counter[str] = collections.Counter()
    by_area: dict[str, collections.Counter[str]] = collections.defaultdict(collections.Counter)
    failed, known, skipped = [], [], []
    for case in cases:
        area = area_of(case.get("classname", ""))
        name = case.get("name", "?")
        problem = case.find("failure") if case.find("failure") is not None else case.find("error")
        skip = case.find("skipped")
        if problem is not None:
            status = "failed"
            failed.append((area, name, (problem.get("message") or problem.text or "").strip()))
        elif skip is not None and skip.get("type") == "pytest.xfail":
            status = "known"
            finding = re.match(r"(F-\d+)", skip.get("message") or "")
            known.append((area, name, finding.group(1) if finding else "?"))
        elif skip is not None:
            status = "skipped"
            skipped.append((area, name, (skip.get("message") or "").strip()))
        else:
            status = "passed"
        totals[status] += 1
        by_area[area][status] += 1

    out = ["## Runlist API tests (dev) · Python + Tavern", ""]
    out.append(
        " · ".join(
            f"{ICON[s]} {label} **{totals[s]}**"
            for s, label in (
                ("passed", "passed"),
                ("failed", "failed"),
                ("known", "known API differences"),
                ("skipped", "skipped"),
            )
            if totals[s]
        )
    )
    out += ["", f"Total: **{len(cases)}**", "", "| Area | ✅ | ❌ | 🟡 | ⏭️ |", "|---|---:|---:|---:|---:|"]
    for area in sorted(by_area):
        c = by_area[area]
        out.append(f"| {area} | {c['passed']} | {c['failed']} | {c['known']} | {c['skipped']} |")

    if failed:
        out += ["", f"### ❌ Failures ({len(failed)})", "", "| Area | Case |", "|---|---|"]
        out += [f"| {a} | {n} |" for a, n, _ in sorted(failed)]
        out += ["", "<details><summary>Messages</summary>", ""]
        for _, name, message in sorted(failed):
            out += [f"**{name}**", "```", message[:1500], "```"]
        out += ["</details>"]
    if known:
        per_finding = collections.Counter(f for _, _, f in known)
        out += [
            "",
            f"### 🟡 Known API differences ({len(known)}, docs/FINDINGS.md)",
            "",
            " · ".join(f"{f} ×{n}" for f, n in sorted(per_finding.items())),
            "",
            "<details><summary>Cases</summary>",
            "",
            "| Area | Case | Finding |",
            "|---|---|---|",
        ]
        out += [f"| {a} | {n} | {f} |" for a, n, f in sorted(known)]
        out += ["", "</details>"]
    if skipped:
        out += ["", f"### ⏭️ Skipped ({len(skipped)})", "", "| Area | Case | Why |", "|---|---|---|"]
        out += [f"| {a} | {n} | {why[:200]} |" for a, n, why in sorted(skipped)]

    markdown = "\n".join(out) + "\n"
    print(markdown)
    if os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(markdown)

    if failed:
        xpass = sum("XPASS" in m for _, _, m in failed)
        hint = f" ({xpass} known differences now pass: remove their known_issue mark)" if xpass else ""
        print(f"Quality gate: FAILED: {len(failed)} failed{hint}")
        return 1
    print(f"Quality gate: passed ({len(known)} known API differences, see docs/FINDINGS.md)")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else "reports/junit.xml"))
