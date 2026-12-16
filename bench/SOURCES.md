# Dataset Sources & Attribution

The Stage 0 benchmark corpus is derived from open AUTO.RIA / Nomeroff-Net
datasets. The source images are downloaded into the local cache
(`~/.cache/lplates-bench/`) and are **not redistributed** in this repository,
in `dist/`, or in the PWA precache. Only metadata, manifests and reports are
committed.

License: [Creative Commons Attribution 4.0 International](https://creativecommons.org/licenses/by/4.0/)
(CC-BY-4.0).

| Source ID | Role | Snapshot | Archive | Size | SHA-256 | Attribution |
|---|---|---|---|---|---|---|
| `nomeroff-ocr-by-2020-10-09` | ocr | 2020-10-09 | `autoriaNumberplateOcrBy-2020-10-09.zip` | 164.3 MB | `a7edb478a004fd9d433421fcd4eb0bddbe0bcaa3b74c3f2fbb1bc6f9554da850` | AUTO.RIA Numberplate OCR BY Dataset, ARS Online OU (Nomeroff-Net) |
| `nomeroff-ocr-ru-2021-09-01` | ocr | 2021-09-01 | `autoriaNumberplateOcrRu-2021-09-01.zip` | 1.4 GB | `35a6fb8054071b53b9410ddc277832564db0cb3ae412831d5d83471892b26039` | AUTO.RIA Numberplate OCR RU Dataset, ARS Online OU (Nomeroff-Net) |
| `nomeroff-ocr-ua-1995-2023-01-26` | ocr | 1995-2023-01-26 | `autoriaNumberplateOcrUa-1995-2023-01-26.zip` | 1.5 GB | `ed2b1bd978912fb7f6aa8d60227563c6f1a5c073a346241cb78b06ad39cf60c5` | AUTO.RIA Numberplate OCR UA Dataset, ARS Online OU (Nomeroff-Net) |
| `nomeroff-ocr-eu-2023-01-30` | ocr | 2023-01-30 | `autoriaNumberplateOcrEu-2023-01-30.zip` | 5.1 GB | `583e1b2c8b9fc4e7ff60703843cc9c7aa85967ba1412dd6f88cb1b54d56d98c5` | AUTO.RIA Numberplate OCR EU Dataset, ARS Online OU (Nomeroff-Net) |
| `nomeroff-detector-2018-11-20` | detector | 2018-11-20 | `autoriaNumberplateDataset-2018-11-20.zip` | 942.1 MB | `b452f7a7af4f314cf375ba915211c80e82cc21a864e14db0cd783f8d6de25789` | AUTO.RIA Numberplate Dataset, ARS Online OU (Nomeroff-Net) |

Upstream archive URLs are declared in `bench/sources.yaml`. Since the
upstream does not publish checksums, `bench/sources.lock` records the
sha256 and size on first download (trust-on-first-use); a changed snapshot
requires an explicit `--accept-new-snapshot` in `scripts/bench/ingest.py`.

License text: https://creativecommons.org/licenses/by/4.0/
