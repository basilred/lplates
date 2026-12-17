# Design

## Context

См. `proposal.md` — Why. После этапа 3: `plateFormats.ts` умеет RU/UA/BY/CZ/DE и возвращает `CountryHypothesis[]`; `useOCR` уже считает `bestHypotheses`, но наружу отдаёт только `text`/`isStable`/`confidence`/`country` (одиночная страна), `CameraScanner` вызывает `onCapture(plate: string)`, `App` хранит `scannedPlate`, `LookupPanel` парсит строку через дублирующий `plateParser.ts`. В `data.json` есть регионы только для `ru`, `ua`, `cz`, `by`; DE — формат для распознавания/будущих данных.

## Goals / Non-Goals

**Goals:**
- Донести ранжированные country-гипотезы от OCR до `LookupPanel` без поломки существующего `onCapture`/UI-потока.
- Сделать `plateParser.ts` тонкой обёрткой над `plateFormats.ts` и убрать расхождение правил.
- Учитывать OCR-контекст при ранжировании/фильтрации результатов, сохранить ручной ввод country-agnostic.
- Логировать `predictedCountry`/`countryHypotheses` в benchmark и считать country-метрики по фактическим гипотезам.
- Проверить полный eval-корпус и отсутствие регрессии false-stable.

**Non-Goals:**
- Не добавлять региональный датасет Германии (`data.json`) — это отдельная работа с данными.
- Не менять модель mini-CNN и этап 5 cleanup.
- Не менять версию/релиз.

## Decisions

### 1. Контракт capture с обратной совместимостью
`CameraScanner.onCapture(plate, context?)`, где `context = { country?, hypotheses }` из `lastResult`. `OCRResult` получает `hypotheses: CountryHypothesis[]`; `onCapture` вызывается с контекстом и при авто-, и при ручном захвате (если результат есть). `App` хранит `{ plate, hypotheses }` и передаёт в `LookupPanel` пропсы `externalQuery`, `externalHypotheses`. При ручном изменении строки контекст сбрасывается, чтобы ввод не зависел от последнего OCR.

### 2. Единый парсер
`src/utils/plateParser.ts` оставляет экспорт `parsePlate(input): IParsedCodes` для совместимости, но внутри вызывает `getHypotheses`/`parsePlateRegion` из `plateFormats.ts`. В `IParsedCodes` добавляется опциональное поле `de?: string[]` (пустое для текущего датасета), generic сохраняет нормализованную и стандартизованную строку. `LookupPanel` также получает `externalHypotheses` и при совпадении с внешним запросом формирует порядок стран: сначала top-гипотеза, затем остальные; результаты из `codeIndex` фильтруются/сортируются по этому порядку. Ручной ввод использует `parsePlate` без изменений семантики, но покрывает больше форматов (UA legacy/DE).

### 3. Консенсус с гипотезой
Буфер консенсуса хранит `{text, conf, minConf, hypotheses}`; stable выбирает кандидата с count>=2, confidence guard, валидными гипотезами. Возвращаемый `OCRResult` содержит `country` (top) и `hypotheses`; телеметрия `__test_ocr_result__` получает `hypotheses: string[]` (страны в ранжированном порядке). Если гипотезы меняются между кадрами, консенсус по тексту сохраняется, но stable берёт пересечение/топ-гипотезу текущего кандидата; при отсутствии общей валидной гипотезы остаётся preview.

### 4. Benchmark и метрики
`e2e/bench/run.spec.ts` пишет в predictions `predictedCountry` и `countryHypotheses` из stable/последнего события (для negative — пустые). `metrics.py` считает country top-1/top-3 по `countryHypotheses` (fallback — существующий расчёт через реестр по `got`), добавляет `predictedCountry` в failures при наличии. `baseline`/старые отчёты остаются совместимыми: отсутствие новых полей → fallback. Новый прогон: `--pipeline-id ts-mini-cnn-country --stage 4 --label stage-4`.

### 5. Тесты
- unit: `plateParser` parity examples; `plateFormats` hypotheses; `LookupPanel` ranking/ordering (pure helper если вынести).
- e2e: `CameraScanner` capture с контекстом через тестовый хук/мок; `LookupPanel` с `externalHypotheses`; существующие тесты сканера/поиска.
- benchmark unit: metrics использует `countryHypotheses` и fallback.

## Risks / Trade-offs

| Риск | Митигация |
|---|---|
| DE нет в `data.json` | гипотеза отображается/передаётся, но список регионов остаётся пустым без ошибки |
| Меняется форма `onCapture` | второй аргумент опционален, старые вызовы и `__test_ocr_capture__` работают |
| Ручной ввод зависит от последнего OCR | контекст привязан к `externalQuery` и сбрасывается при вводе |
| Расхождение парсера и реестра | тесты parity на всех примерах `bench/formats.yaml` |
| Ошибки country-метрик на старых отчётах | fallback на реестр при отсутствии `predictedCountry` |
