import json
import shutil
import tempfile
import unittest
from pathlib import Path

from fidelity_audit.benchmark import verify_benchmark


DATA = Path(__file__).resolve().parents[1] / "data/study-2026-11-14"


class BenchmarkTests(unittest.TestCase):
    def test_export_replays_all_candidate_observations_and_sensitivity(self):
        result = verify_benchmark(DATA)
        self.assertEqual(result["observations_rescored"], 1840)
        self.assertEqual(result["candidate_audits_replayed"], 22)
        self.assertFalse(result["native_baselines_replayed_from_this_export"])
        drop = next(row for row in result["results"] if row["condition"] == "drop20")
        self.assertEqual(drop["alarms"], 3)
        self.assertEqual(drop["alarms_if_api_errors_were_correct"], 1)

    def test_changed_export_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory) / "data"
            shutil.copytree(DATA, root)
            path = root / "summary.json"
            summary = json.loads(path.read_text())
            summary["groups"][0]["alarms"] = 1
            path.write_text(json.dumps(summary))
            with self.assertRaises(ValueError):
                verify_benchmark(root)


if __name__ == "__main__":
    unittest.main()
