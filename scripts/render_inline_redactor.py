#!/usr/bin/env python3
"""Keep the inline redactor in security-scan.yml in sync with its source.

scripts/trufflehog_redact.py is the single source of truth. The reusable
workflow cannot check this repository out at run time, so it carries a copy
as a heredoc in the "Write redactor" step. This tool regenerates that copy.

    python3 -I scripts/render_inline_redactor.py          # rewrite the workflow
    python3 -I scripts/render_inline_redactor.py --check  # exit 1 if stale
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / "scripts" / "trufflehog_redact.py"
WORKFLOW = ROOT / ".github" / "workflows" / "security-scan.yml"
TAG = "REDACTOR_PY"
INDENT = " " * 10  # the heredoc sits inside a `run: |` block at this depth


def render(workflow_text: str, source_text: str) -> str:
    if "${{" in source_text or any(line.strip() == TAG for line in source_text.splitlines()):
        raise SystemExit("redactor source contains '${{' or the heredoc tag; cannot inline it safely")
    lines = workflow_text.split("\n")
    opener = [i for i, ln in enumerate(lines) if ln.rstrip().endswith(f"<<'{TAG}'")]
    if len(opener) != 1:
        raise SystemExit(f"expected exactly one <<'{TAG}' opener in the workflow, found {len(opener)}")
    start = opener[0] + 1
    end = next((i for i in range(start, len(lines)) if lines[i].strip() == TAG), None)
    if end is None:
        raise SystemExit(f"no closing {TAG} line after the opener")
    body = [(INDENT + ln) if ln else "" for ln in source_text.rstrip("\n").split("\n")]
    return "\n".join(lines[:start] + body + lines[end:])


def main(argv: list[str]) -> int:
    check = "--check" in argv
    current = WORKFLOW.read_text()
    rendered = render(current, SOURCE.read_text())
    if rendered == current:
        return 0
    if check:
        print(f"{WORKFLOW.relative_to(ROOT)} is out of date; run: python3 -I scripts/render_inline_redactor.py", file=sys.stderr)
        return 1
    WORKFLOW.write_text(rendered)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
