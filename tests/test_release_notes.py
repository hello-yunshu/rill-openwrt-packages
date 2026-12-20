import json
import re
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class ReleaseNotesTests(unittest.TestCase):
    def test_current_release_notes_document_manager_patch(self):
        version = (ROOT / "VERSION").read_text(encoding="utf-8").strip()
        runtime_recipe = (ROOT / "package/rill-runtime/Makefile").read_text(encoding="utf-8")
        manager_recipe = (ROOT / "package/rill-runtime-manager/Makefile").read_text(encoding="utf-8")
        runtime_release = re.search(r"(?m)^PKG_RELEASE:=(\d+)$", runtime_recipe).group(1)
        manager_release = re.search(r"(?m)^PKG_RELEASE:=(\d+)$", manager_recipe).group(1)
        metadata = json.loads((ROOT / "metadata/rill-runtime.json").read_text(encoding="utf-8"))
        self.assertEqual(str(metadata["package"]["release"]), runtime_release)

        tag = f"v{version}-r{runtime_release}"
        notes = (ROOT / f"docs/release-notes/{tag}.md").read_text(encoding="utf-8")
        self.assertIn(f"`rill-runtime-manager` 1.0.0-r{manager_release}", notes)
        self.assertIn("repair", notes)
        self.assertIn("refresh", notes)
        self.assertIn("compatible", notes)

        workflow = (ROOT / ".github/workflows/release.yml").read_text(encoding="utf-8")
        self.assertIn("docs/release-notes/${TAG}.md", workflow)
        self.assertIn("--notes-file", workflow)


if __name__ == "__main__":
    unittest.main()
