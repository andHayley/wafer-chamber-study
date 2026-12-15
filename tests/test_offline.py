"""Regression checks for the public replay. No network or model required."""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from evaluation.replay import reproduce as score
from evaluation.validation import validate


class TestReplay(unittest.TestCase):
    def test_split_and_seed_separation(self):
        split = score.load_split()
        self.assertEqual(sum(map(len, split.values())), 114)
        self.assertEqual(sum(bool(t) for group in split.values() for t in group.values()), 84)
        seen = set()
        for group in split.values():
            seeds = {lot.split("-")[0] for lot in group}
            self.assertTrue(seen.isdisjoint(seeds))
            seen.update(seeds)

    def test_missing_and_multiple_labels(self):
        labels = {"exposed": {"27", "8"}, "empty": {"17"}, "control": set()}
        ranking = {"exposed": ["17", "8", "27"], "empty": [], "control": ["8"]}
        self.assertEqual(score.hits(labels, ranking, 1), set())
        self.assertEqual(score.hits(labels, ranking, 3), {"exposed"})

    def test_duplicate_contexts_and_missing_readings(self):
        base = dict(score.read("cards")[0], n_evaluable="1", strength="0.1")
        cards = [
            dict(base, id="A", chamber="17"),
            dict(base, id="B", chamber="17"),
            dict(base, id="C", chamber="8"),
            dict(base, id="D", chamber="3", n_evaluable="0", strength="1.0"),
        ]
        self.assertEqual(score.order(cards), (["8", "17", "3"], ["C", "B", "D"]))

    def test_stable_partition_preserves_every_context(self):
        cards = {"x": {"evaluable": 0, "strength": 1.0},
                 "a": {"evaluable": 5, "strength": .2},
                 "y": {"evaluable": 5, "strength": 0},
                 "b": {"evaluable": 5, "strength": .9}}
        original = ["x", "a", "y", "b"]
        self.assertEqual(validate.move_signals_first(original, cards), ["a", "b", "x", "y"])
        self.assertEqual(original, ["x", "a", "y", "b"])

    def test_unexpected_data_files_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(score, "DATA", Path(tmp)):
            (Path(tmp) / "SHA256SUMS").write_text("", encoding="ascii")
            (Path(tmp) / "unlisted.csv").write_text("x", encoding="ascii")
            with self.assertRaisesRegex(ValueError, "checksum"):
                score.verify_files()

    def test_end_to_end_from_another_directory(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = subprocess.run(
                [sys.executable, "-B", str(ROOT / "evaluation" / "run.py"), "--details"],
                cwd=tmp, capture_output=True, text=True, timeout=60,
            )
        self.assertEqual(result.returncode, 0, result.stderr)
        out = " ".join(result.stdout.split())
        for expected in (
            "fixed 63.3% 83.3% 83.3% 86.7%",
            "single 43.3% 53.3% 63.3% 78.3% 200,554 21.92s",
            "multi 40.0% 51.7% 63.3% 80.0% 178,135 20.93s",
            "Valid agent lists: 140 / 160",
            "both hit: 50, rule only: 26, agent only: 0, both miss: 44",
            "matched-multi draft / final Top-1: 8 / 8 gains: 0 losses: 0",
            "independent initial misses corrected: 0 / 6 | transcription errors detected: 7 / 13",
            "risk-single [22, 23, 26, 28]",
            "risk-multi [21, 23, 27, 28]",
            "S10105-L495, chamber 27, heater_temp_c, 8 target readings within the injection interval, 2 alarms",
            "Workflow-only paired differences: 7 across 4 lots",
            "All offline checks passed.",
        ):
            self.assertIn(expected, out)


if __name__ == "__main__":
    unittest.main()
