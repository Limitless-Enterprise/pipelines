#!/usr/bin/env python3
"""Redact TruffleHog JSONL on the runner and emit W-0001 artifacts."""
from __future__ import annotations

import datetime
import hashlib
import json
import os
import sys
from typing import Any

SCHEMA_FINDING = "w0001.trufflehog-finding.v1"
SCHEMA_SUMMARY = "w0001.trufflehog-summary.v1"

# ADR 0005 allowlist keys; excluded from leak substring probes (metadata only).
STRUCTURAL_KEYS = frozenset(
    {
        "schema",
        "detector",
        "detector_type",
        "decoder",
        "verified",
        "verification_error",
        "file",
        "line",
        "commit",
        "committed_at",
        "fingerprint",
    }
)


def parse_raw_line(line: str) -> tuple[dict[str, Any] | None, list[str]]:
    line = line.strip()
    if not line.startswith("{"):
        return None, []
    r = json.loads(line)
    git = ((r.get("SourceMetadata") or {}).get("Data") or {}).get("Git") or {}
    secrets: list[str] = []
    for k in ("Raw", "RawV2", "Redacted"):
        if r.get(k):
            secrets.append(str(r[k]))
    detector = str(r.get("DetectorName") or "unknown")
    commit = str(git.get("commit") or "")
    path = str(git.get("file") or "")
    lineno = int(git.get("line") or 0)
    fp = hashlib.sha256(f"{detector}|{commit}|{path}|{lineno}".encode()).hexdigest()
    record = {
        "schema": SCHEMA_FINDING,
        "detector": detector,
        "detector_type": r.get("DetectorType"),
        "decoder": r.get("DecoderName"),
        "verified": bool(r.get("Verified")),
        "verification_error": bool(r.get("VerificationError")),
        "file": path,
        "line": lineno,
        "commit": commit,
        "committed_at": git.get("timestamp"),
        "fingerprint": fp,
    }
    return record, secrets


def parse_raw_jsonl(path: str) -> tuple[list[dict[str, Any]], list[str]]:
    records: list[dict[str, Any]] = []
    secrets: list[str] = []
    with open(path) as f:
        for line in f:
            record, found = parse_raw_line(line)
            if record is None:
                continue
            records.append(record)
            secrets.extend(found)
    return records, secrets


def redacted_jsonl_text(records: list[dict[str, Any]]) -> str:
    return "".join(json.dumps(x, sort_keys=True) + "\n" for x in records)


def leak_probe_text(records: list[dict[str, Any]]) -> str:
    slim = [{k: v for k, v in r.items() if k not in STRUCTURAL_KEYS} for r in records]
    return redacted_jsonl_text(slim)


def secret_slices(secrets: list[str]) -> list[str]:
    parts: list[str] = []
    for s in secrets:
        parts.append(s)
        parts.extend(s.split(":"))
    return parts


def find_redaction_leak(secrets: list[str], records: list[dict[str, Any]]) -> str | None:
    probe = leak_probe_text(records)
    for part in secret_slices(secrets):
        if len(part) >= 6 and part in probe:
            return part
    return None


def assert_redaction_clean(secrets: list[str], records: list[dict[str, Any]]) -> None:
    leaked = find_redaction_leak(secrets, records)
    if leaked is not None:
        print("::error title=security-baseline::redaction check failed; no output written")
        sys.exit(2)


def write_artifacts(records: list[dict[str, Any]], secrets: list[str], out_dir: str) -> int:
    assert_redaction_clean(secrets, records)
    text = redacted_jsonl_text(records)
    with open(os.path.join(out_dir, "trufflehog-findings.jsonl"), "w") as f:
        f.write(text)

    verified = [x for x in records if x["verified"]]
    unknown = [x for x in records if not x["verified"] and x["verification_error"]]
    unverified = [x for x in records if not x["verified"] and not x["verification_error"]]
    summary = {
        "schema": SCHEMA_SUMMARY,
        "pipeline_version": os.environ.get("PIPELINE_VERSION"),
        "trufflehog_version": os.environ.get("TRUFFLEHOG_VERSION"),
        "repository": os.environ["REPO"],
        "sha": os.environ.get("GITHUB_SHA"),
        "ref": os.environ["REF"],
        "event": os.environ["EVENT"],
        "mode": os.environ["MODE"],
        "run_id": int(os.environ["RUN_ID"]),
        "run_attempt": int(os.environ["RUN_ATTEMPT"]),
        "scanned_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
        "verified": len(verified),
        "unknown": len(unknown),
        "unverified": len(unverified),
    }
    with open(os.path.join(out_dir, "trufflehog-summary.json"), "w") as f:
        json.dump(summary, f, indent=1)

    private = os.environ.get("IS_PRIVATE") == "true"
    md = [
        f"### TruffleHog ({summary['mode']} scan): {len(verified)} verified, {len(unknown)} unknown",
        "",
    ]
    if records and private:
        md += ["| Detector | File | Line | Commit | Verified |", "|---|---|---|---|---|"]
        for x in sorted(records, key=lambda x: not x["verified"])[:25]:
            f_ = x["file"].replace("|", "\\|").replace("<", "&lt;")[:100]
            status = "yes" if x["verified"] else ("unknown" if x["verification_error"] else "no")
            md.append(f"| {x['detector']} | `{f_}` | {x['line']} | {x['commit'][:10]} | {status} |")
    elif records:
        by: dict[str, int] = {}
        for x in records:
            by[x["detector"]] = by.get(x["detector"], 0) + 1
        md.append(
            "Public repo: locations are omitted here. Detectors: "
            + ", ".join(f"{k} ×{v}" for k, v in sorted(by.items()))
        )
        md.append("Run `trufflehog git file://. --results=verified,unknown` locally to locate them.")
    if verified:
        md += [
            "",
            "**A verified secret is live. Rotate it first; removing it from git does not revoke it.** "
            "Runbook: srs `cross-app/W-0001-security-baseline/05-planning/history-sweep-and-rotation.md`.",
        ]
    md_text = "\n".join(md) + "\n"
    with open(os.path.join(out_dir, "summary.md"), "w") as f:
        f.write(md_text)
    step_summary = os.environ.get("GITHUB_STEP_SUMMARY")
    if step_summary:
        with open(step_summary, "a") as f:
            f.write(md_text)
    github_output = os.environ.get("GITHUB_OUTPUT")
    if github_output:
        with open(github_output, "a") as f:
            f.write(f"verified={len(verified)}\n")
    return len(verified)


def main() -> None:
    raw_path = sys.argv[1]
    out = os.path.join(os.environ["RUNNER_TEMP"], "out")
    os.makedirs(out, exist_ok=True)
    records, secrets = parse_raw_jsonl(raw_path)
    write_artifacts(records, secrets, out)


if __name__ == "__main__":
    main()