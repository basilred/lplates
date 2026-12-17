import json
import tempfile
import unittest
from pathlib import Path

from PIL import Image

from nomeroff import load_detector_images, parse_ocr_records


class NomeroffAdapterTest(unittest.TestCase):
    def _write_ocr_slice(self, root: Path, count: int = 10, include_invalid: bool = False):
        img_dir = root / "train" / "img"
        ann_dir = root / "train" / "ann"
        img_dir.mkdir(parents=True)
        ann_dir.mkdir(parents=True)
        image = Image.new("RGB", (80, 20), color=(255, 255, 255))
        for index in range(count):
            stem = f"{index}_sample"
            image.save(img_dir / f"{stem}.png")
            payload = {
                "name": stem,
                "description": f"{1000 + index}AB7",
                "size": {"width": 80, "height": 20},
                "moderation": {"isModerated": 1},
            }
            (ann_dir / f"{stem}.json").write_text(json.dumps(payload), encoding="utf-8")
        if include_invalid:
            stem = "bad_format"
            image.save(img_dir / f"{stem}.png")
            (ann_dir / f"{stem}.json").write_text(
                json.dumps({"name": stem, "description": "not-a-plate"}),
                encoding="utf-8",
            )

    def test_ocr_adapter_matches_json_and_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_ocr_slice(root, 10)
            dataset = {
                "id": "unit-by",
                "role": "ocr",
                "country": "by",
                "allowedCountries": ["by"],
            }
            records, stats = parse_ocr_records(dataset, root=root, quiet=True)
            self.assertEqual(len(records), 10)
            self.assertEqual(stats["annotations"], 10)
            self.assertEqual(stats["matchedImages"], 10)
            self.assertEqual(stats["byCountry"], {"by": 10})
            self.assertEqual(records[0]["expected"], "1000AB7")
            self.assertEqual(records[0]["relImage"], "train/img/0_sample.png")

    def test_ocr_adapter_filters_invalid_and_tags_suspect(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            self._write_ocr_slice(root, 2, include_invalid=True)
            ann = root / "train" / "ann" / "0_sample.json"
            payload = json.loads(ann.read_text(encoding="utf-8"))
            payload["moderation"]["predicted"] = "9999ZZ9"
            ann.write_text(json.dumps(payload), encoding="utf-8")

            dataset = {
                "id": "unit-by",
                "role": "ocr",
                "country": "by",
                "allowedCountries": ["by"],
            }
            records, stats = parse_ocr_records(dataset, root=root, quiet=True)
            self.assertEqual(len(records), 2)
            self.assertEqual(stats["invalidFormat"], 1)
            suspects = [record for record in records if "label-suspect" in record["tags"]]
            self.assertEqual(len(suspects), 1)

    def test_cz_and_de_filter_in_eu_source(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img_dir = root / "train" / "img"
            ann_dir = root / "train" / "ann"
            img_dir.mkdir(parents=True)
            ann_dir.mkdir(parents=True)
            image = Image.new("RGB", (100, 24), color=(255, 255, 255))
            samples = {
                "cz": "1A23456",
                "de": "BAB123",
                "other": "RLS03775",
            }
            # DE must be excluded by allowedCountries: [cz].
            for name, label in samples.items():
                image.save(img_dir / f"{name}.png")
                (ann_dir / f"{name}.json").write_text(
                    json.dumps({"description": label}), encoding="utf-8"
                )
            dataset = {
                "id": "unit-eu",
                "role": "ocr",
                "country": "eu",
                "allowedCountries": ["cz"],
            }
            records, stats = parse_ocr_records(dataset, root=root, quiet=True)
            by_expected = {record["expected"]: record["country"] for record in records}
            self.assertEqual(by_expected, {"1A23456": "cz"})
            self.assertEqual(stats["invalidFormat"], 2)

    def test_detector_via_annotations(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            train = root / "train"
            train.mkdir(parents=True)
            Image.new("RGB", (200, 100), color=(120, 120, 120)).save(
                train / "1orig.jpeg"
            )
            via = {
                "_via_img_metadata": {
                    "1orig.jpeg": {
                        "filename": "1orig.jpeg",
                        "regions": [
                            {
                                "shape_attributes": {
                                    "name": "rect",
                                    "x": 20,
                                    "y": 30,
                                    "width": 100,
                                    "height": 20,
                                }
                            }
                        ],
                    }
                }
            }
            (train / "via_region_data.json").write_text(
                json.dumps(via), encoding="utf-8"
            )
            # load_detector_images resolves through the cache, so patch source_root.
            import nomeroff

            original = nomeroff.source_root
            nomeroff.source_root = lambda _source_id: root
            try:
                images = load_detector_images(
                    {"id": "unit-detector", "role": "detector"}, quiet=True
                )
            finally:
                nomeroff.source_root = original
            self.assertEqual(len(images), 1)
            self.assertEqual(images[0]["boxes"], [[20.0, 30.0, 120.0, 50.0]])


if __name__ == "__main__":
    unittest.main()
