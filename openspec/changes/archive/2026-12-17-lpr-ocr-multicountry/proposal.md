# Proposal

## Why

Этап 3 дал локальную mini-CNN и TS-реестр форматов, но сканер передаёт в `LookupPanel` только строку номера: ранжированные country-гипотезы и уверенность теряются, а `plateParser.ts` дублирует старые правила и не знает про DE/UA-legacy. Из-за этого межстрановой слой не доведён до пользователя, а стабильные ошибки (23 wrong-stable на stage-3) нельзя отфильтровать по согласованной стране/гипотезе.

## What Changes

- Прокинуть ранжированные country-гипотезы из `useOCR` через `CameraScanner.onCapture` в `App` и `LookupPanel` (строку и метаданные захвата).
- Учитывать country-гипотезы и уверенность в консенсусе/guard: stable выбирает согласованную страну, при неоднозначности сохраняет ранжированный список; ручной ввод остаётся country-agnostic.
- Перевести `plateParser.ts` на единый `plateFormats.ts` (убрать дублирование правил), расширить разбор для всех поддерживаемых форматов RU/UA/BY/CZ/DE и сохранить совместимость `IParsedCodes`.
- В `LookupPanel` использовать контекст OCR (страна/гипотезы) для приоритизации/фильтрации результатов; для стран без регионального датасета (DE) корректно показывать отсутствие региональных данных, не ломая поиск.
- Сохранить/расширить DEV-телеметрию и Playwright-раннер: писать в предсказания `predictedCountry` и `countryHypotheses`; в `metrics.py` считать country top-1/top-3 по предсказанным гипотезам (с fallback на реестр).
- Добавить unit/e2e тесты на country-контекст, парсер и UI; прогнать полный eval-корпус с `--pipeline-id ts-mini-cnn-country --stage 4 --label stage-4` и сравнить с baseline/stage-3.

## Capabilities

### New Capabilities
- нет

### Modified Capabilities
- `ocr-scanner`: захват и LookupPanel получают ранжированные country-гипотезы; парсер использует единый TS-реестр форматов.

## Impact

| Слой | Что затронуто |
|---|---|
| `src/utils/plateFormats.ts`, `src/utils/plateParser.ts` | единый реестр, парсинг регионов и гипотез для RU/UA/BY/CZ/DE |
| `src/hooks/useOCR.ts`, `src/components/CameraScanner/CameraScanner.tsx` | `OCRResult`/телеметрия/onCapture с country-гипотезами |
| `src/App/App.tsx`, `src/components/LookupPanel/LookupPanel.tsx` | передача и использование OCR-контекста для ранжирования/фильтрации |
| `e2e/bench/run.spec.ts`, `scripts/bench/metrics.py` | predictedCountry/countryHypotheses в predictions и метриках |
| тесты/документация | unit/e2e, README/LPR_ARCHITECTURE/bench README |
| версия/релиз | не меняются |
