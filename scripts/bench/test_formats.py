import unittest

from formats import classify_plate, get_registry, is_valid_for_country, match_country


class FormatsRegistryTest(unittest.TestCase):
    def test_task_examples(self):
        self.assertEqual(match_country("AA1122AX"), "ua")
        self.assertEqual(match_country("00093XM"), "ua")
        self.assertEqual(match_country("A123BC77"), "ru")
        self.assertEqual(match_country("1234AB7", allowed=["by", "ru"]), "by")
        self.assertEqual(match_country("1A23456"), "cz")
        self.assertEqual(match_country("BAB123"), "de")

    def test_hypotheses_are_ranked(self):
        hypotheses = classify_plate("AA1122AX")
        self.assertTrue(hypotheses)
        self.assertEqual(hypotheses[0]["country"], "ua")
        self.assertGreater(hypotheses[0]["confidence"], 0)

    def test_allowed_countries_filter(self):
        self.assertIsNone(match_country("AA1122AX", allowed=["de", "cz"]))
        self.assertEqual(
            classify_plate("1AB2345", allowed=["de", "cz"])[0]["country"], "cz"
        )

    def test_invalid_labels(self):
        for value in ["", "1234567", "ABC", "A1234BC", "12-34-AB"]:
            self.assertFalse(is_valid_for_country(value, "ua"), value)
        self.assertFalse(is_valid_for_country("AA1122AX", "de"))

    def test_ru_formats_and_by_not_confused(self):
        for value in ["A123BC77", "AB123477", "1234AB77", "AB12377", "A123477", "AB123A77"]:
            self.assertTrue(is_valid_for_country(value, "ru"), value)
        self.assertTrue(is_valid_for_country("1234AB7", "by"))
        self.assertTrue(is_valid_for_country("AB12347", "by"))
        self.assertFalse(is_valid_for_country("1234AB77", "by"))

    def test_region_parsing_parity_with_ts_parser(self):
        registry = get_registry()
        self.assertEqual(registry.parse_region("AA1122AX", "ua"), "AA")
        self.assertEqual(registry.parse_region("A123BC77", "ru"), "77")
        self.assertEqual(registry.parse_region("1234AB-7", "by"), "7")
        self.assertEqual(registry.parse_region("1A2 3456", "cz"), "A")


if __name__ == "__main__":
    unittest.main()
