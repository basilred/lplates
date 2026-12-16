# Tasks

## 1. Единый парсер и реестр

- [x] 1.1 Перевести `plateParser.ts` на `plateFormats.ts` (`getHypotheses`/`parsePlateRegion`), расширить `IParsedCodes` для UA legacy/DE и сохранить совместимость; подтвердить unit-тестами parity примеров RU/UA/BY/CZ/DE и generic
- [x] 1.2 Добавить в `plateFormats.ts` helper ранжирования/фильтрации гипотез для UI (если нужно) и подтвердить unit-тестами порядок стран и пустой список

## 2. Контекст OCR → App → LookupPanel

- [x] 2.1 Расширить `OCRResult`/`__test_ocr_result__` полем `hypotheses` и передавать `{country, hypotheses}` через `CameraScanner.onCapture(plate, context?)` в `App`; подтвердить unit/e2e-тестами авто-/ручной захват и обратную совместимость
- [x] 2.2 В `LookupPanel` принимать `externalHypotheses`, ранжировать/фильтровать результаты по стране, сбрасывать контекст при ручном вводе и корректно обрабатывать DE без региональных данных; подтвердить unit/e2e-тестами

## 3. Консенсус и телеметрия

- [x] 3.1 Обновить консенсус/guard в `useOCR`: хранить гипотезы в кандидатах, выбирать stable только с валидной согласованной гипотезой, сохранить confidence guard и false-stable=0; подтвердить unit/e2e-тестами
- [x] 3.2 Обновить Playwright-раннер `e2e/bench/run.spec.ts`: писать `predictedCountry`/`countryHypotheses` в predictions, не ломая схему negative/старых запусков; подтвердить на smoke/5 фикстурах

## 4. Метрики и проверки

- [x] 4.1 Обновить `metrics.py`: country top-1/top-3 по `countryHypotheses` с fallback на реестр, `predictedCountry` в failures; подтвердить unit-тестами на синтетических предсказаниях со старым и новым форматом
- [x] 4.2 Обновить `bench/README.md`, `README.md`, `LPR_ARCHITECTURE.md` под этап 4 (контекст гипотез, DE без regional data, команда прогона); проверить согласованность нумерации 0–5
- [x] 4.3 Прогнать `smoke` и полный eval-корпус с `--pipeline-id ts-mini-cnn-country --stage 4 --label stage-4`, сохранить отчёт и сравнить с baseline/stage-3; проверить country top-1/top-3, exact-match, stable precision, false-stable и `manifestSha256`
- [x] 4.4 Выполнить интеграционную проверку: `npm test`, `npm run build` (без OpenCV/Tesseract/bench-артефактов), e2e сканера/поиска, `openspec validate lpr-ocr-multicountry --strict`; убедиться, что версия/релизные файлы не изменены

## Workflow follow-up

- Review stage-4 report (country metrics, stable precision, wrong-stable, false-stable) before archiving.
- Keep release/version changes out of stage 4; archive after acceptance.
