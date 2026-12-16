import contextlib
import io
import unittest

from common import ProgressBar, iter_progress, progress_bar


class ProgressTest(unittest.TestCase):
    def test_non_tty_progress_prints_start_update_and_final(self):
        stream = io.StringIO()
        with progress_bar(4, "parse demo", unit="file", stream=stream, min_interval=0) as bar:
            for _ in range(4):
                bar.update(1)
        lines = stream.getvalue().splitlines()
        self.assertGreaterEqual(len(lines), 3)
        self.assertIn("parse demo", lines[0])
        self.assertIn("0/4", lines[0])
        self.assertTrue(any("2/4 ( 50.0%)" in line for line in lines))
        self.assertIn("done", lines[-1])
        self.assertIn("4/4 (100.0%)", lines[-1])

    def test_quiet_progress_prints_nothing(self):
        stream = io.StringIO()
        with progress_bar(2, "quiet", quiet=True, stream=stream) as bar:
            bar.update(2)
        self.assertEqual(stream.getvalue(), "")

    def test_bytes_progress_uses_human_units(self):
        stream = io.StringIO()
        with progress_bar(2048, "download", unit="B", stream=stream, min_interval=0) as bar:
            bar.update(1024)
        text = stream.getvalue()
        self.assertIn("1.0 KB/2.0 KB", text)
        self.assertIn("KB/s", text)

    def test_iter_progress_yields_all_items_and_reports_completion(self):
        stream = io.StringIO()
        with contextlib.redirect_stderr(stream):
            result = list(
                iter_progress(range(5), desc="features", total=5, unit="img")
            )
        self.assertEqual(result, [0, 1, 2, 3, 4])
        self.assertIn("features", stream.getvalue())
        self.assertIn("5/5 (100.0%)", stream.getvalue())

    def test_progress_bar_can_be_used_directly(self):
        stream = io.StringIO()
        bar = ProgressBar(2, "manual", stream=stream, min_interval=0)
        bar.update(2)
        bar.close()
        self.assertIn("2/2 (100.0%)", stream.getvalue())


if __name__ == "__main__":
    unittest.main()
