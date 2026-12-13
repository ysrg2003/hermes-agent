"""Unit tests for scratch/review_test.py."""
import os
import tempfile
import unittest

from scratch.review_test import average, classify, load_rows, parse_percent


class ReviewTestCases(unittest.TestCase):
    def test_average_empty_returns_zero(self):
        self.assertEqual(average([]), 0)

    def test_average_non_empty(self):
        self.assertEqual(average([2, 4, 6]), 4.0)

    def test_parse_percent_valid(self):
        self.assertEqual(parse_percent("75%"), 75)

    def test_parse_percent_malformed_returns_none(self):
        self.assertIsNone(parse_percent("12.5%"))
        self.assertIsNone(parse_percent("abc"))

    def test_classify_boundary_70_is_reachable(self):
        self.assertEqual(classify(91), "high")
        self.assertEqual(classify(71), "medium")
        self.assertEqual(classify(70), "medium-low")
        self.assertEqual(classify(69), "low")

    def test_load_rows_reads_and_closes_file(self):
        fd, path = tempfile.mkstemp(suffix=".csv")
        os.close(fd)
        try:
            with open(path, "w", encoding="utf-8") as f:
                f.write("a,b\n1,2\n")
            rows = load_rows(path)
            self.assertEqual(rows, [["a", "b\n"], ["1", "2\n"]])
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
