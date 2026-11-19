import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import trufflehog_redact as tr  # noqa: E402


def trufflehog_git_line(
    *,
    detector: str,
    raw: str,
    commit: str,
    file_path: str = "config.env",
    line: int = 12,
    verified: bool = True,
) -> str:
    payload = {
        "DetectorName": detector,
        "DetectorType": 4,
        "DecoderName": "PLAIN",
        "Raw": raw,
        "Verified": verified,
        "VerificationError": False,
        "SourceMetadata": {"Data": {"Git": {"commit": commit, "file": file_path, "line": line}}},
    }
    return json.dumps(payload)


class TrufflehogRedactLeakCheckTest(unittest.TestCase):
    def test_detector_name_overlap_does_not_fail_leak_check(self) -> None:
        commit = "a1b2c3d4e5f6789012345678901234567890abcd"
        raw_line = trufflehog_git_line(
            detector="GitHub",
            raw="ghp_GitHubPersonalAccessToken987654321",
            commit=commit,
        )
        record, secrets = tr.parse_raw_line(raw_line)
        assert record is not None
        self.assertIsNone(tr.find_redaction_leak(secrets, [record]))

    def test_commit_hex_overlap_does_not_fail_leak_check(self) -> None:
        commit = "deadbeefcafebabe1234567890abcdef12345678"
        raw_line = trufflehog_git_line(
            detector="Generic",
            raw="api_key=1234567890abcdefEXTRA",
            commit=commit,
        )
        record, secrets = tr.parse_raw_line(raw_line)
        assert record is not None
        self.assertIsNone(tr.find_redaction_leak(secrets, [record]))

    def test_non_structural_field_leak_still_fails(self) -> None:
        commit = "0000000000000000000000000000000000000001"
        raw_line = trufflehog_git_line(
            detector="Generic",
            raw="supersecretvalue",
            commit=commit,
        )
        record, secrets = tr.parse_raw_line(raw_line)
        assert record is not None
        record["exposed"] = "supersecretvalue"
        leaked = tr.find_redaction_leak(secrets, [record])
        self.assertEqual(leaked, "supersecretvalue")


if __name__ == "__main__":
    unittest.main()