from pathlib import Path
import tempfile
import unittest

from wat_fra_report.results.run_root import RunRootResolutionError, resolve_run_root


class RunRootResolutionTests(unittest.TestCase):
    def test_rejects_candidates_when_no_run_root_exists(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            study = Path(directory)

            with self.assertRaisesRegex(
                FileNotFoundError, "No metadata-derived run root exists"
            ):
                resolve_run_root(study, ("runs/missing", "runs/also-missing"))

    def test_rejects_multiple_existing_run_roots(self) -> None:
        with tempfile.TemporaryDirectory() as directory:
            study = Path(directory)
            first = study / "runs" / "first"
            second = study / "runs" / "second"
            first.mkdir(parents=True)
            second.mkdir(parents=True)

            with self.assertRaises(RunRootResolutionError) as raised:
                resolve_run_root(study, ("runs/first", "runs/second"))

        message = str(raised.exception)
        self.assertIn("Conflicting metadata-derived run roots", message)
        self.assertIn(str(first.resolve()), message)
        self.assertIn(str(second.resolve()), message)


if __name__ == "__main__":
    unittest.main()
