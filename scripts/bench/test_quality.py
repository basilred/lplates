import tempfile
import unittest
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter

from quality import evaluate_image, phash, phash_distance, tilt_score


def _plate_image(blurred: bool = False) -> Image.Image:
    image = Image.new("L", (160, 40), 235)
    draw = ImageDraw.Draw(image)
    draw.rectangle((3, 3, 156, 36), outline=15, width=2)
    for index, char in enumerate("A123BC77"):
        x = 18 + index * 16
        draw.rectangle((x, 9, x + 10, 30), fill=15)
        draw.rectangle((x + 3, 13, x + 7, 26), fill=235)
        draw.rectangle((x, 9 + (ord(char) % 3), x + 10, 12), fill=235)
    if blurred:
        image = image.filter(ImageFilter.GaussianBlur(3))
    return image


class QualityTest(unittest.TestCase):
    def test_features_and_phash_are_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "plate.png"
            _plate_image().save(path)
            first = evaluate_image(path)
            second = evaluate_image(path)
            self.assertEqual(first, second)
            self.assertIn(first["difficulty"], {"clean", "medium", "hard"})
            self.assertEqual(len(first["phash"]), 16)
            self.assertGreaterEqual(first["blur"], 0)
            self.assertGreaterEqual(first["contrast"], 0)
            self.assertGreaterEqual(first["tilt"], 0)

    def test_phash_similarity(self):
        sharp = _plate_image()
        blurred = _plate_image(blurred=True)
        self.assertLess(phash_distance(phash(sharp), phash(blurred)), 20)

    def test_tilt_axis_aligned_is_small(self):
        image = _plate_image()
        self.assertLess(tilt_score(image), 5.0)


if __name__ == "__main__":
    unittest.main()
