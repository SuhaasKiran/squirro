import contextlib
import io
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import main


class FakeSource:
    batch_size = 10

    def __init__(self):
        self.query = ""
        self.api_key = "test-key"
        self.disconnected = False

    def getDataBatch(self, batch_size):
        yield [
            {"_id": "1", "headline.main": "A private test headline"},
            {"_id": "2", "headline.main": "Another headline"},
        ]

    def disconnect(self):
        self.disconnected = True


class MainTests(unittest.TestCase):
    def test_saves_json_and_prints_only_metadata(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "results.json"
            stdout = io.StringIO()

            with patch.object(main, "NYTimesSource", FakeSource):
                with contextlib.redirect_stdout(stdout):
                    result = main.main(
                        [
                            "--query",
                            "test query",
                            "--output",
                            str(output_path),
                            "--max-batches",
                            "1",
                        ]
                    )

            self.assertEqual(result, 0)
            self.assertEqual(
                json.loads(output_path.read_text(encoding="utf-8")),
                [
                    {"_id": "1", "headline.main": "A private test headline"},
                    {"_id": "2", "headline.main": "Another headline"},
                ],
            )
            self.assertIn("Articles retrieved: 2", stdout.getvalue())
            self.assertIn("Elapsed time:", stdout.getvalue())
            self.assertIn("Errors: none", stdout.getvalue())
            self.assertNotIn("A private test headline", stdout.getvalue())

    def test_reports_error_without_writing_results(self):
        class ErrorSource(FakeSource):
            def getDataBatch(self, batch_size):
                raise RuntimeError("test failure")

        with tempfile.TemporaryDirectory() as temporary_directory:
            output_path = Path(temporary_directory) / "results.json"
            stdout = io.StringIO()

            with patch.object(main, "NYTimesSource", ErrorSource):
                with contextlib.redirect_stdout(stdout):
                    result = main.main(["--output", str(output_path)])

            self.assertEqual(result, 1)
            self.assertFalse(output_path.exists())
            self.assertIn("Articles retrieved: 0", stdout.getvalue())
            self.assertIn("Errors: RuntimeError", stdout.getvalue())

    def test_default_output_path_uses_query_and_timestamp(self):
        with tempfile.TemporaryDirectory() as temporary_directory:
            stdout = io.StringIO()
            original_directory = os.getcwd()
            os.chdir(temporary_directory)
            try:
                with patch.object(main, "NYTimesSource", FakeSource):
                    with contextlib.redirect_stdout(stdout):
                        result = main.main(
                            ["--query", "Silicon Valley", "--max-batches", "1"]
                        )
            finally:
                os.chdir(original_directory)

            output_files = list((Path(temporary_directory) / "output").glob("*.json"))

            self.assertEqual(result, 0)
            self.assertEqual(len(output_files), 1)
            self.assertRegex(
                output_files[0].name,
                r"^[0-9]{8}T[0-9]{12}_Silicon_Valley\.json$",
            )
            self.assertNotIn(" ", output_files[0].name)


if __name__ == "__main__":
    unittest.main()
