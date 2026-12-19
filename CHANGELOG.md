# Changelog

## [2.12.0](https://github.com/basilred/lplates/compare/v2.11.0...v2.12.0) (2026-12-19)


### Features

* harden OCR accuracy with corpus v2 and precision guard ([ad22ebf](https://github.com/basilred/lplates/commit/ad22ebf0be68d345714ca59100f5d4cd196ae76d))
* harden OCR accuracy with corpus v2 and precision guard ([04e242a](https://github.com/basilred/lplates/commit/04e242a9cb454b20bf6b5b248a93792b87bd9e3d))

## [2.11.0](https://github.com/basilred/lplates/compare/v2.10.2...v2.11.0) (2026-12-17)

### Highlights

- **OCR перестроен с нуля**: OpenCV.js и Tesseract с CDN заменены на fixed-ROI
  TS-препроцессинг, сегментацию символов и локальную int8 mini-CNN (36 классов
  `A-Z`/`0-9`) с весами в bundle; приложение работает офлайн без загрузки
  моделей и worker-ов с внешних CDN.
- **Мульти-страновой реестр форматов**: RU/UA (новый и легаси)/BY/DE/CZ в TS;
  ранжированные country-гипотезы прокидываются из OCR в `LookupPanel`, парсер
  использует единый реестр.
- **Benchmark-стенд**: детерминированный eval-корпус 300 кадров, train-пул
  77 571 записи, прогресс длинных операций, отчёты `BASELINE.json`/`HISTORY.md`,
  метрики exact-match, CER, country top-1/top-3, false-stable, stable precision,
  wrong-stable и latency.
- **Сборка очищена**: удалены OpenCV.js, Tesseract, мёртвые модели
  `char_classifier` и скрипт их загрузки; `dist` уменьшен с **15 954 639** до
  **780 168 байт** (~0,74 МиБ).

### Метрики (один и тот же eval-корпус 300 кадров)

| Метрика | Baseline (stage 0) | Текущий релиз (stage 4) |
|---|---:|---:|
| Exact-match (all, 280 позитивов) | 0.7% (2) | **11.4% (32)** |
| Exact-match RU | 2.5% (2/80) | **16.2% (13/80)** |
| Exact-match UA | 0.0% | **2.5%** |
| Exact-match DE | 0.0% | **10.0%** |
| Exact-match CZ | 0.0% | **26.7%** |
| Exact-match BY | 0.0% | **10.0%** |
| CER | 98.8% | **82.7%** |
| Country top-1 / top-3 | 0.7% | **22.5%** |
| False-stable (негативы) | 0.0% | **0.0%** |
| Stable precision (позитивы) | — | **58.2% (32/55)** |
| Wrong-stable positives | — | 23 |
| Latency p50 / p95 | 374 / 392 ms | 362 / 384 ms |
| Размер `dist` | 15.95 MB | **0.78 MB** |

Ограничения релиза: absolute RU exact-match 16.2% и stable precision 58.2%
(23 wrong-stable positives) ещё недостаточны для продакшн-надежности; UA даёт
2.5%; для DE пока нет регионального датасета в `data.json`. Следующий этап —
повышение точности (данные/сегментация, модель, форматное декодирование,
калибровка уверенности и field-test).

### Проверки

- Vitest: 46 тестов; Python unit-тесты: 37; Playwright e2e: 20.
- `npm run build`: успешно; в `dist` нет OpenCV/Tesseract/bench-артефактов.
- OpenSpec: все change этапов 0–5 реализованы, спецификации обновлены и
  заархивированы.

### Features

* add benchmark harness and stage 0 OCR baseline ([a3a2479](https://github.com/basilred/lplates/commit/a3a247994e994dbd5a9fe0be4df0df1f6d37263f))
* add plate isolation and character segmentation preprocessing ([fe030e2](https://github.com/basilred/lplates/commit/fe030e277499b16c81b56379de40765307e42cce))
* integrate ranked country hypotheses with lookup ([6544c86](https://github.com/basilred/lplates/commit/6544c86ee27846f58f0058ef0be59c16c27a3f4b))
* overhaul OCR with local mini-CNN and multi-country lookup ([f25c01e](https://github.com/basilred/lplates/commit/f25c01eb08b9bcd76062ae1c3ca921bebe1a3995))
* replace OpenCV detection with fixed ROI TS preprocessing ([d47831a](https://github.com/basilred/lplates/commit/d47831a4f8b97b0dc9902304ebb32a08c0a4d55e))
* replace Tesseract with local mini-CNN and format registry ([40fb472](https://github.com/basilred/lplates/commit/40fb472fe201e7c02a6ce3ea793e2b8b5dfd08de))

## [2.10.2](https://github.com/basilred/lplates/compare/v2.10.1...v2.10.2) (2026-07-27)


### Bug Fixes

* remove @tensorflow/tfjs, strengthen TypeScript strictness (closes [#71](https://github.com/basilred/lplates/issues/71)) ([#74](https://github.com/basilred/lplates/issues/74)) ([f88919a](https://github.com/basilred/lplates/commit/f88919abad6722bdeb70aa00b868d28919af7e32))
* replace react-simple-maps with custom d3-geo implementation ([#77](https://github.com/basilred/lplates/issues/77)) ([fb20021](https://github.com/basilred/lplates/commit/fb20021e14dcf6ed357e1284c90628bb0040f3d9)), closes [#67](https://github.com/basilred/lplates/issues/67)

## [2.10.1](https://github.com/basilred/lplates/compare/v2.10.0...v2.10.1) (2026-05-23)


### Bug Fixes

* **ci:** add .npmrc with legacy-peer-deps to resolve react-simple-maps peer conflict on deploy ([#68](https://github.com/basilred/lplates/issues/68)) ([7a63d89](https://github.com/basilred/lplates/commit/7a63d89240d9c105aae66f96b27921291d690684))

## [2.10.0](https://github.com/basilred/lplates/compare/v2.9.0...v2.10.0) (2026-05-23)


### Features

* **ci:** merge deploy job inline into release-please workflow ([#65](https://github.com/basilred/lplates/issues/65)) ([2e18f4d](https://github.com/basilred/lplates/commit/2e18f4db40a7cc25521d3055de0aebef685cd716))
* **localization:** implement ID-based region localization (issue [#59](https://github.com/basilred/lplates/issues/59)) ([#60](https://github.com/basilred/lplates/issues/60)) ([b644fc7](https://github.com/basilred/lplates/commit/b644fc7f9d384f4bac4fe20b80777bf33b9f9a04))

## [2.9.0](https://github.com/basilred/lplates/compare/v2.8.0...v2.9.0) (2026-05-21)


### Features

* **ci:** add release-please and gh-pages deployment workflows ([b4fde18](https://github.com/basilred/lplates/commit/b4fde185d45b29d01d051b4c2ae4edb3f9a73c77))
* **ci:** automate releases and GitHub Pages deployment ([dda8bb3](https://github.com/basilred/lplates/commit/dda8bb3135104e40add48c46ce1f066a6cf3de1d))


### Bug Fixes

* **ci:** update release-please action and suppress Node 20 deprecation warnings ([#64](https://github.com/basilred/lplates/issues/64)) ([2d12b5b](https://github.com/basilred/lplates/commit/2d12b5b684eb7e1e283de8c0d1cc822ad2c977ff))
