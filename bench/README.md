# LPR-бенчмарк (этап 0)

Локальный стенд для измерения качества и скорости OCR-сканера без изменения
пользовательского поведения приложения. Этап 0 создаёт воспроизводимый корпус,
прогоняет **реальный** пайплайн через Playwright и сохраняет отчёты, по которым
можно сравнивать этапы рефакторинга.

## Что лежит где

| Путь | Назначение |
|---|---|
| `bench/sources.yaml` | Снапшоты открытых датасетов AUTO.RIA / Nomeroff-Net (CC BY 4.0) |
| `bench/sources.lock` | Зафиксированные размер и sha256 архивов (trust-on-first-use) |
| `bench/formats.yaml` | Декларативный реестр форматов RU / UA / BY / DE / CZ |
| `bench/corpus.yaml` | Seed, квоты, сложность, параметры ROI-рендера |
| `bench/thresholds.yaml` | Пороги регрессии для `metrics.py` |
| `bench/SOURCES.md` | Атрибуция и лицензия источников |
| `bench/results/BASELINE.json` | Эталонный отчёт первого прогона (не перезаписывается) |
| `bench/results/HISTORY.md` | Лента сохранённых прогонов |
| `bench/results/runs/` | Отчёты всех прогонов (в git) |
| `bench/results/raw/` | Сырые `predictions.jsonl` и метаданные (в git не попадают) |
| `scripts/bench/` | Python-инструментарий: ingest, нормализация, форматы, качество, выборка, метрики |
| `e2e/bench/run.spec.ts` | Playwright-раннер по `manifest.json` |

Тяжёлые архивы, распакованные изображения и собранный корпус хранятся вне git в
`~/.cache/lplates-bench/` (переопределяется переменной `LPLATES_BENCH_CACHE`).
В репозиторий попадают только конфиги, манифесты, отчёты и документация.
Изображения не перераспространяются в `dist` и PWA-кэше.

## Установка окружения

Нужны Python 3.11+ (проверено на 3.15) и уже установленный Node/Playwright.

```bash
python3 -m venv .venv-bench
.venv-bench/bin/pip install -r scripts/bench/requirements.txt
```

Зависимости dev-only: `Pillow`, `tqdm`, `PyYAML`. Runtime-приложение их не
использует.

Юнит-тесты инструментария (без сети):

```bash
.venv-bench/bin/python -m unittest discover -s scripts/bench -t scripts/bench -v
```

## Индикация прогресса

Долгие операции (`ingest.py`: скачивание/хэширование/распаковка,
`build_corpus.py`: парсинг аннотаций, извлечение признаков, рендер и негативы)
показывают прогресс с количеством, процентом, скоростью и ETA. В терминале это
анимированный `tqdm`-бар; в IDE/CI и при перенаправлении stderr — периодические
строки. Флаг `--quiet` отключает прогресс и сводки. У Playwright-раннера
длинного прогона есть строки `[bench] N/300 (...)` каждые
`BENCH_PROGRESS_EVERY` фикстур (по умолчанию 10).

## Скачивание источников

```bash
# План без сети и записи на диск
.venv-bench/bin/python scripts/bench/ingest.py --dry-run

# Всё сразу (~9.7 GB архивов; потребуется ~30 GB свободного места на первый запуск)
.venv-bench/bin/python scripts/bench/ingest.py

# По одному источнику / алиасу: by, ru, ua, eu, detector
.venv-bench/bin/python scripts/bench/ingest.py --only by
```

`ingest.py` показывает прогресс (байты, скорость, ETA), поддерживает докачку
через HTTP Range (`.part`), проверяет свободное место, пишет `bench/sources.lock`
и распаковывает только нужные каталоги (`ann/`, `img/`, `train/` детектора).
Повторный запуск использует кэш. Если снапшот изменился, скрипт остановится с
понятной ошибкой; осознанное обновление — только с `--accept-new-snapshot`.

## Сборка корпуса

```bash
# Held-out eval: 300 кадров (RU 80, UA 80, EU 90 [DE/CZ], BY 30, негативы 20)
.venv-bench/bin/python scripts/bench/build_corpus.py --split eval

# Отдельный пул для будущего обучения (без пересечения групп номеров с eval)
.venv-bench/bin/python scripts/bench/build_corpus.py --split train

# Или оба сразу
.venv-bench/bin/python scripts/bench/build_corpus.py --split all
```

Сборщик:
- нормализует подписи (регистр, кириллические двойники → латиница);
- проверяет формат по реестру стран и отбрасывает невалидные/нецелевые записи;
- считает признаки сложности (blur, контраст, наклон, размер) и pHash;
- группирует кадры по нормализованному номеру + источнику, делит eval/train по
  хэшу группы и не допускает утечки одного номера в оба сплита;
- ограничивает число кадров на номер и дедуплицирует по pHash;
- рендерит `tight` и `roi` (520:112, поля 8–12 %, сдвиг и фон из детекторного
  набора) и режет негативы вне bbox размеченных номеров;
- пишет `manifest.json` с `manifestSha256`, `SOURCES.md` и counts по странам и
  сложности; при нехватке квот печатает предупреждения.

Готовый eval-манифест: `~/.cache/lplates-bench/corpus/v1/manifest.json`.
`--limit N` обрезает манифест для быстрых smoke-прогонов (не для baseline).

## Запуск бенчмарка

```bash
# Точечный smoke: один эталонный кадр, проверка что сканер и OCR поднимаются
npx playwright test -c playwright.bench.config.ts --grep smoke

# Быстрый прогон первых 5 фикстур
BENCH_LIMIT=5 npx playwright test -c playwright.bench.config.ts --grep benchmark

# Полный прогон eval-корпуса
npx playwright test -c playwright.bench.config.ts --grep benchmark
```

Раннер поднимает dev-сервер (`https://localhost:5173/lplates/`), мокает камеру
через `canvas.captureStream(30)` → `getUserMedia`, открывает сканер для каждой
фикстуры и читает read-only событие `__test_ocr_result__` (в production-сборке
событие отключено). Результаты пишутся в
`bench/results/raw/predictions.jsonl` (+ `.meta.json`). Переменные окружения:
`BENCH_MANIFEST`, `BENCH_OUT`, `BENCH_LIMIT`, `BENCH_POSITIVE_TIMEOUT_MS`,
`BENCH_NEGATIVE_TIMEOUT_MS`, `BENCH_PROGRESS_EVERY`.

Ограничение black-box подхода: раннер измеряет время от клика до первого
стабильного результата и число обработанных кадров, но не даёт по-стадийную
latency (детекция/варп/распознавание). Это будет уточнено после выделения
чистых функций на следующих этапах.

Фикстуры статичны, поэтому при полном отсутствии текста после
`BENCH_NO_SIGNAL_FRAMES` (по умолчанию 4) обработанных кадров прогон
завершается досрочно как таймаут: дальнейшие идентичные кадры не могут дать
консенсус. Если появился хотя бы один непустой превью-результат, раннер ждёт
полный `BENCH_POSITIVE_TIMEOUT_MS`. Это ускоряет baseline, не меняя смысл
метрик качества (latency/frames-to-stable считаются только по стабильным
результатам).

## Пайплайны этапов 1–4

- **Этап 1 (`ts-fixed-roi+tesseract`)**: fixed ROI 520:112, TS-препроцессинг
  вместо OpenCV.js, text gate, Tesseract.
- **Этап 2 (`ts-segmented+tesseract`)**: выделение плашки, адаптивная
  бинаризация, проекционная сегментация в полосу 520:112, Tesseract.
- **Этап 3 (`ts-mini-cnn`)**: исправленная сегментация в глифы `32×32`,
  локальная mini-CNN на 36 классов `A–Z/0–9` без Tesseract/CDN, TS-реестр
  форматов RU/UA/BY/DE/CZ и confidence/format guard для stable capture.
  Модель обучается dev-only скриптами `scripts/ocr/export_charset.py` и
  `scripts/ocr/train_mini_cnn.py` (прогресс по стадиям/эпохам) на train-пуле
  этапа 0; веса лежат в `src/models/charMiniCnnModel.ts`.
- **Этап 4 (`ts-mini-cnn-country`)**: ранжированные country-гипотезы
  прокидываются из OCR через `CameraScanner`/`App` в `LookupPanel`, парсер
  использует единый TS-реестр форматов, а benchmark пишет
  `predictedCountry`/`countryHypotheses` и считает country top-1/top-3 по ним
  (с fallback на реестр).

```bash
# Smoke после изменения пайплайна
npx playwright test -c playwright.bench.config.ts --grep smoke

# Полный прогон и отчёт этапа 4
npx playwright test -c playwright.bench.config.ts --grep "benchmark:"
.venv-bench/bin/python scripts/bench/metrics.py \
  --predictions bench/results/raw/predictions.jsonl \
  --label stage-4 --stage 4 --pipeline-id ts-mini-cnn-country

# Сравнение с baseline
NEW=$(ls -t bench/results/runs/*__stage-4__*.json | head -1)
.venv-bench/bin/python scripts/bench/metrics.py \
  --compare bench/results/BASELINE.json --with "$NEW"
```

Отчёты этапов 1–2 сохранены в `HISTORY.md` (`ts-fixed-roi+tesseract` и
`ts-segmented+tesseract`). Этап 4 (UI/межстрановой слой) остаётся следующим
нереализованным этапом; этап 5 выполнен досрочно. Для этапа 3 дополнительно считаются
`stablePrecision`, `wrongStableCount` и `wrongStableRate`; пороги
`minStablePrecision`/`maxWrongStableRate` заданы в `bench/thresholds.yaml`.

## Метрики и отчёты

```bash
# Посчитать метрики, сохранить отчёт и обновить HISTORY.md
.venv-bench/bin/python scripts/bench/metrics.py \
  --predictions bench/results/raw/predictions.jsonl \
  --label baseline --stage 0

# Сравнить с эталоном (проверяет совпадение manifestSha256)
.venv-bench/bin/python scripts/bench/metrics.py \
  --compare bench/results/BASELINE.json \
  --with bench/results/runs/<ISO>__<label>__<commit>.json
```

`metrics.py` считает exact-match, CER (расстояние Левенштейна), country
top-1/top-3 (через реестр форматов, а не только по ожидаемой стране),
false-stable на негативах, latency p50/p95 и frames-to-stable p50/p95. В отчёте
есть срезы `byCountry`, `byFamily`, `byDifficulty`, а также `failures[]` с
конкретными ошибочными кадрами.

- `BASELINE.json` — копия первого сохранённого прогона; не перезаписывается.
- Повторный прогон создаёт новый файл в `runs/` (коллизия имени получает
  суффикс), `HISTORY.md` дополняется строкой.
- Если `manifestSha256` у сравниваемых отчётов различается, `--compare`
  печатает предупреждение и помечает сравнение как некорректное.
- `--no-save` и `--no-thresholds` отключают запись/пороги для отладки.
- `bench/thresholds.yaml` задаёт минимальные значения метрик; при регрессии
  скрипт возвращает ненулевой код выхода.

Пример таблицы сравнения и полная схема отчёта — в
`openspec/changes/archive/2026-12-16-lpr-benchmark-harness/design.md`.

## Ограничения этапа 0

- **Текущий пайплайн распознаёт только российские номера.** `flexiblePattern` и
  whitelist символов в `src/hooks/useOCR.ts` заточены под RU-формат, поэтому
  baseline по UA/DE/CZ/BY ожидаемо пустой и не считается регрессией. Осмысленная
  проверка этапа 0 и сравнение «до/после» — по RU-срезу; остальные страны уже
  лежат в корпусе и станут основным сигналом этапов 4–5.
- Field-test фотографии с телефона **не входят** в корпус: на текущий момент
  доступны только российские номера, а корпус должен покрывать разные страны.
  Их добавление запланировано на более поздний этап (только eval, никогда train).
- Корпус строится из вырезанных кропов Nomeroff, поэтому `roi`-вариант имитирует
  рамку видоискателя, но не заменяет реальную съёмку. Абсолютные значения
  точности могут быть оптимистичнее реальных; важны относительные сравнения
  между этапами и проблемные срезы.
- Стенд локальный и не подключён к CI.

## Дорожная карта OCR-рефакторинга

- **Этап 0 (реализован):** корпус, Playwright-раннер, метрики, baseline.
  Поведение приложения и зависимости не меняются.
- **Этап 1 (реализован):** собственный TS-препроцессинг и фиксированный ROI
  (рамка 520:112) вместо `opencv.js`; лёгкий gate «есть ли текст», без
  полнокадровой детекции; отчёт `stage-1` в `HISTORY.md`.
- **Этап 2 (реализован, бывший 1.5):** выделение плашки, адаптивная бинаризация,
  проекционная сегментация символов и полоса 520:112; отчёт `stage-2` в
  `HISTORY.md`; распознавание всё ещё Tesseract + RU-only.
- **Этап 3 (реализован, бывший 2):** локальная mini-CNN вместо Tesseract для
  символов A–Z/0–9, TS-реестр форматов RU/UA/BY/DE/CZ, offline-инференс без
  CDN, confidence/format guard; отчёт `stage-3` в `HISTORY.md`.
- **Этап 4 (бывший 3):** страно-независимое распознавание в два слоя (символы +
  ранжированные гипотезы стран + консенсус кадров), интеграция с `LookupPanel`.
- **Этап 5 (реализован досрочно после этапа 3; бывший 4):** удаление мёртвых моделей
  `public/models/char_classifier` и `scripts/download-libs.js`; `dist` уменьшен с
  ~5.6 МБ до ~0.8 МБ, сборка больше не скачивает ассеты; финальная проверка пройдена.

Каждый этап подтверждается новым прогоном `metrics.py` и сравнением с
`BASELINE.json`; изменение корпуса требует нового baseline и явной пометки
несовместимости старых отчётов.

## Лицензия и атрибуция

Источники — открытые датасеты AUTO.RIA / Nomeroff-Net под лицензией
[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/). Атрибуция и sha256
архивов перечислены в `bench/SOURCES.md`. Изображения используются локально и
не распространяются вместе с приложением.
