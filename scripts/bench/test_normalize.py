import unittest

from normalize import normalize_plate


class NormalizePlateTest(unittest.TestCase):
    def test_cyrillic_lookalikes_to_latin(self):
        self.assertEqual(normalize_plate("А123ВС77"), "A123BC77")
        self.assertEqual(normalize_plate("ка1234вк"), "KA1234BK")

    def test_spaces_and_hyphens_removed(self):
        self.assertEqual(normalize_plate("AA 1122 AX"), "AA1122AX")
        self.assertEqual(normalize_plate("A-123-BC-77"), "A123BC77")

    def test_digits_and_mixed(self):
        self.assertEqual(normalize_plate("1A2 3456"), "1A23456")

    def test_empty(self):
        self.assertEqual(normalize_plate(""), "")
        self.assertEqual(normalize_plate("  --- "), "")


if __name__ == "__main__":
    unittest.main()
