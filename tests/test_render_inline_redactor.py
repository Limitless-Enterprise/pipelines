import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import render_inline_redactor as r  # noqa: E402


class InlineRedactorSync(unittest.TestCase):
    def setUp(self):
        self.workflow = r.WORKFLOW.read_text()
        self.source = r.SOURCE.read_text()

    def test_workflow_embeds_current_source(self):
        self.assertEqual(r.render(self.workflow, self.source), self.workflow)

    def test_stale_copy_is_detected(self):
        self.assertNotEqual(r.render(self.workflow, self.source + "# drift\n"), self.workflow)

    def test_unsafe_source_is_refused(self):
        with self.assertRaises(SystemExit):
            r.render(self.workflow, self.source + "x = '${{ secrets.X }}'\n")

    def test_embedded_body_dedents_to_source(self):
        lines = self.workflow.split("\n")
        start = next(i for i, ln in enumerate(lines) if ln.endswith("<<'REDACTOR_PY'")) + 1
        end = next(i for i in range(start, len(lines)) if lines[i].strip() == "REDACTOR_PY")
        body = "\n".join(ln[len(r.INDENT):] if ln else "" for ln in lines[start:end])
        self.assertEqual(body, self.source.rstrip("\n"))


if __name__ == "__main__":
    unittest.main()
