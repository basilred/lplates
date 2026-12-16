# Tasks

## 1. Исправление сегментации и извлечение глифов

- [ ] 1.1 Исправить потерю символов/региона в `roiPreprocessor.ts`: не удалять региональные цифры и внутренние компоненты, отсекать только рамку/разделитель и шум, добавить fallback-проходы сегментации; подтвердить unit-тестом на синтетической плашке с регионом и разделителем
- [ ] 1.2 Добавить извлечение нормализованных глифов `32×32` из боксов символов и структуру результата `{boxes, glyphs}` (плюс совместимость существующего strip/тестов); подтвердить unit-тестами размеров, порядка и инверсии глифов

## 2. Модель и обучение (dev-only)

- [ ] 2.1 Реализовать `scripts/ocr/export_charset.ts` на общих pure-функциях препроцессора: экспорт char-патчей и меток только из train-пула с групповым train/val разделением; подтвердить запуском на train-манифесте, индикацией прогресса и отчётом количества классов/примеров
- [ ] 2.2 Реализовать `scripts/ocr/train_mini_cnn.py` с отдельным train-окружением и аугментациями; обучить компактную CNN и экспортировать квантованные веса в `src/models/charMiniCnnModel.ts` (цель ≤ ~150 КБ); подтвердить val accuracy, размер файла и tqdm-прогресс по эпохам/батчам
- [ ] 2.3 Реализовать чистый TS-инференс `src/utils/charMiniCnn.ts` и подтвердить unit-тестами детерминированность, форму softmax, argmax и уверенности на фиксированных входах

## 3. Реестр форматов и интеграция в сканер

- [ ] 3.1 Перенести реестр RU/UA/BY/DE/CZ в `src/utils/plateFormats.ts` (с генерацией данных из `bench/formats.yaml` или эквивалентной синхронизацией) с ранжированными гипотезами; подтвердить unit-тестами примеров `AA1122AX→ua`, `A123BC77→ru`, `1234AB7→by`, `1A23456→cz`, `BAB123→de` и пустого результата
- [ ] 3.2 Перевести `useOCR` с Tesseract на mini-CNN + реестр форматов, добавить confidence/format guard для stable и сохранить консенсус, превью, авто-/ручной захват, тестовые хуки; подтвердить unit-/e2e-тестами
- [ ] 3.3 Удалить `tesseract.js` из зависимостей и runtime-кода, убедиться в отсутствии запросов к Tesseract CDN; подтвердить `npm ls tesseract.js` (пусто), e2e-тестом с заблокированным CDN и `npm run build`

## 4. Метрики и защита от регрессий

- [ ] 4.1 Добавить в `metrics.py` `stablePrecision`, `wrongStableCount` (в aggregate и срезах), вывод в `--compare` и предупреждение о несопоставимом числе latency-сэмплов; подтвердить unit-тестами на синтетических предсказаниях и обновлёнными отчётами
- [ ] 4.2 Добавить пороги `minStablePrecision`/`maxWrongStableRate` (после ревью stage-3) и проверить срабатывание на искусственном прогоне ниже порога; обновить `bench/thresholds.yaml`

## 5. Стенд, документация и проверки

- [ ] 5.1 Обновить `bench/README.md`, `LPR_ARCHITECTURE.md`, `README.md` под этап 3: mini-CNN, реестр форматов, offline-режим, новые метрики/пороги; проверить согласованность нумерации 0–5
- [ ] 5.2 Прогнать `smoke` и полный eval-корпус с `--pipeline-id ts-mini-cnn --stage 3 --label stage-3`, сохранить отчёт и сравнить с baseline/stage-2; проверить RU exact-match, CER, stable precision, false-stable, `manifestSha256` и отсутствие CDN-запросов
- [ ] 5.3 Выполнить интеграционную проверку: `npm test`, `npm run build` (бюджет dist, нет Tesseract/OpenCV/bench-артефактов), e2e сканера, `openspec validate lpr-ocr-mini-cnn --strict`; убедиться, что версия/релизные файлы не изменены

## Workflow follow-up

- Review stage-3 report (exact-match, stable precision, wrong-stable, false-stable, latency sample size) before archiving.
- Keep release/version changes out of stage 3; archive after acceptance.
