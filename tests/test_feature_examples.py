from importlib.util import find_spec
from pathlib import Path
import subprocess
import sys
import unittest


ROOT = Path(__file__).resolve().parents[1]
FEATURES = ROOT / "examples" / "features"


class FeatureExamplesTests(unittest.TestCase):
    def test_all_feature_examples_run(self):
        demos = sorted(FEATURES.glob("*/app.py"))
        guides = sorted(FEATURES.glob("*/README.md"))
        self.assertTrue(demos)
        self.assertEqual([path.parent for path in demos], [path.parent for path in guides])

        for demo in demos:
            module = ".".join(demo.relative_to(ROOT).with_suffix("").parts)
            with self.subTest(feature=demo.parent.name):
                self.assertIn(f"python -m {module}", demo.with_name("README.md").read_text())
                if demo.parent.name == "pytest_fixture" and find_spec("pytest") is None:
                    self.skipTest("requires the pytest extra")
                result = subprocess.run(
                    [sys.executable, "-m", module], cwd=ROOT,
                    capture_output=True, text=True, timeout=30,
                )
                self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
