# Tasks

## 1. Выделение плашки и адаптивная бинаризация

- [x] 1.1 Реализовать поиск светлой связной компоненты плашки в ROI (центр/fallback на trimmed ROI) и подтвердить unit-тестом на плашке с тёмным фоном
- [x] 1.2 Реализовать адаптивный локальный порог по интегральному изображению с сохранением полярности и подтвердить unit-тестами на неравномерном освещении/тёмном фоне

## 2. Проекционная сегментация и strip

- [x] 2.1 Реализовать проекционную сегментацию символов, фильтрацию геометрии и сборку канонической полосы 520×112; подтвердить unit-тестом на синтетической строке символов
- [x] 2.2 Реализовать безопасный fallback при <4 найденных боксах и обновить метрики результата (`plateBounds`, `segmented`, `charCount`); подтвердить unit-тестом fallback
- [x] 2.3 Проверить, что text gate по-прежнему отсекает пустой кадр и что новый strip совместим с текущим Tesseract-путём; подтвердить unit-тестами и `npm test`

## 3. Документация и нумерация этапов

- [x] 3.1 Обновить `bench/README.md`, `LPR_ARCHITECTURE.md`, `README.md` и описание нового пайплайна: этап 1 — fixed ROI, этап 2 — segmentation, этапы 3–5 — mini-CNN/multi-country/cleanup; проверить согласованность упоминаний
- [x] 3.2 Проверить, что `openspec validate lpr-ocr-plate-segmentation --strict` проходит и версия/релизные файлы не изменены

## 4. Стенд

- [x] 4.1 Прогнать `smoke` и полный eval-корпус 300 кадров с `--pipeline-id ts-segmented+tesseract --stage 2 --label stage-2`, сохранить отчёт и сравнить с `BASELINE.json` и stage-1; проверить RU-метрики, CER, false-stable и валидный `manifestSha256`
- [x] 4.2 Выполнить интеграционную проверку: `npm test`, `npm run build`, e2e `camera-scanner.spec.ts`, отсутствие OpenCV/bench-артефактов в `dist`

## Workflow follow-up

- Review stage-2 report against stage-1/baseline before deciding whether preprocessing is sufficient for mini-CNN.
- Archive the change after review; keep release/version changes out of stage 2.
