# Design

## Context

См. `proposal.md` — Why. Текущая модель: 2 conv-блока, 37.5 КБ int8, val char accuracy 75.8% на 30 848 глифах из 4 095 плашек; 3 905 из 8 000 плашек отброшены при экспорте. В train-пуле v1 без DE 70 130 записей; отсутствуют `G,Q,W`, редкие `D,V,R,F,N`. В v1-корпусе 60 DE-кадров; `data.json` содержит регионы только RU/UA/BY/CZ.

## Goals / Non-Goals

**Goals:**
- Убрать DE из runtime/бенчмарка/обучения и зафиксировать corpus v2 + новый baseline.
- Поднять долю успешного экспорта charset и качество символов за счёт полного non-DE пула, балансировки и синтетики.
- Поднять char accuracy и, как следствие, exact-match/стабильность без роста false-stable.
- Заменить argmax-постобработку на вероятностное форматное декодирование и precision-first guard.

**Non-Goals:**
- Не возвращать DE и не добавлять региональные данные Германии.
- Не вводить формальный field-test этап (≤20 RU-фото — только ручной sanity-check).
- Не менять публичный UX/локализацию, версию и релизный процесс.
- Не отказываться от чистого TS-инференса и офлайн-режима.

## Decisions

### 1. Удаление DE и corpus v2
- Убрать DE из `bench/formats.yaml`, `plateFormatsData.ts`, `plateParser.ts`, тестов, `README.md`/`LPR_ARCHITECTURE.md`; в `bench/sources.yaml` EU-источник `allowedCountries: [cz]`.
- `bench/corpus.yaml` → `version: v2`: квоты RU 80, UA 80, CZ 90, BY 30, negatives 20; train-пул v2 без DE (70 130 записей).
- v1-артефакты в `bench/results/` не перезаписываются; результаты v2 кладутся в `bench/results/v2/` (`BASELINE.json`, `HISTORY.md`, `runs/`). `metrics.py` поддерживает/по умолчанию использует v2, команды README явно указывают report-dir. Старые отчёты v1 остаются историческими.

### 2. Сегментация и экспорт charset v2
- В `roiPreprocessor.ts` исправить фильтрацию: сохранять региональные цифры/маленькие боксы, не пропускать разделитель как символ, корректно удалять рамку/фон; использовать несколько масок/порогов и выбирать вариант с максимальным покрытием ширины плашки.
- `scripts/ocr/export_charset.py`: параметризовать манифестом v2 (`train/manifest.json` v2), экспортировать весь non-DE train-пул с прогрессом (линейно ~20–25 мин), считать долю успешных плашек и распределение боксов; train/val split по group hash (salted, не пересекается с eval).
- Добавить `scripts/ocr/generate_synthetic_glyphs.py`: рендер 36 классов системными шрифтами (Arial/Helvetica/Times/Courier и др.), аугментации (сдвиг, поворот ±8°, масштаб, размытие, шум, контраст, обрезка), добивать редкие/отсутствующие классы до целевого минимума (например 1 500 примеров/класс); синтетика только для train, val — только реальные группы.
- В отчёте экспорта фиксировать class counts, missing/rare classes, долю успешных плашек. DE-данные не использоваться.

### 3. Более сильная mini-CNN
- Архитектура без жёсткого лимита: компактная CNN с 3–4 conv-блоками (например 1→16→32→48→64 с MaxPool/ReLU), Dense → 128 → 36; целевой размер int8 ~100–200 КБ; возможны residual/BN в обучении с фолдингом BN в conv при экспорте (инференс остаётся простым TS-циклом).
- Обучение (numpy/PyTorch dev-only): больше эпох, learning-rate schedule, label smoothing, class weights, dropout, аугментации, early stopping по val accuracy; валидация на group-split; после квантизации проверить accuracy quantized модели, а не только float.
- Экспорт весов/метаданных с версией модели и confusion matrix/метриками по классам в stats. TS-инференс `charMiniCnn.ts` возвращает top-k/полные вероятности для декодера.
- Оценка: char accuracy, per-class recall, confusion matrix; цель — заметный рост с 75.8% (ориентир >90–93%) без экспоненциального роста времени обучения.

### 4. Вероятностное форматное декодирование
- Новый модуль `src/utils/plateDecoder.ts`: принимает последовательность глифов с `Float32Array` вероятностями, генерирует кандидатов (beam search с учётом удаления до 2 шумовых глифов/разделителей и визуальных замен `0/O`, `1/I/7`, `8/B`, `T/7`, `X/K`) и скорит их через `plateFormats` (RU/UA/BY/CZ).
- Возвращает `{text, country, hypotheses, confidence, margin, alternatives}`; confidence — калиброванная последовательностная уверенность (среднее/минимум log-prob или softmax score + temperature scaling, параметры калибровки из val).
- DE-совпадения отбрасываются; если валидного кандидата нет — preview без auto-capture.

### 5. Precision-first guard и консенсус
- Калибровка temperature/thresholds только на validation split (не eval). Хранить параметры в `src/models/charMiniCnnModel.ts`/`src/utils/ocrConfig.ts`.
- Stable требует: consensus ≥2 кадров, одинаковый top-country/формат, `confidence ≥ calibratedThreshold`, `margin ≥ threshold`, валидные гипотезы; при сомнении — preview и накопление новых кадров. Возможен отдельный более высокий порог для авто-захвата, чем для preview.
- Цели: stable precision ≥85–90%, wrong-stable → 0, false-stable = 0; допустимо временное снижение recall ради precision. Пороги/кривые precision-recall документируются в отчёте.
- 20 RU-фото из личного архива можно использовать только как ручной sanity-check (не метрика, не train, не gate); формальный field-test пропущен.

### 6. Метрики и проверки
- В `bench/metrics.py`/раннере: `stablePrecision`, `wrongStableCount`, `falseStable`, `countryTop1/3`, exact-match/CER как раньше; добавить `glyphCountMatchRate` (если predictions содержат `glyphCount`/`expectedLength`) и dev-метрики качества charset (char accuracy, confusion matrix, quantized accuracy) в отчёт тренера.
- `e2e/bench/run.spec.ts` и `metrics.py` по умолчанию используют corpus v2/config; поддержка `--manifest`/`--report-dir` для v1 сохраняется.
- Baseline v2: прогнать текущую stage-4 модель на corpus v2, сохранить `bench/results/v2/BASELINE.json`; затем improvement-прогон `--pipeline-id ts-mini-cnn-v2 --stage 6 --label accuracy-v2` (тот же manifest) и сравнить. Пороги v2 обновить после ревью.

## Risks / Trade-offs

| Риск | Митигация |
|---|---|
| Без DE пропадают буквы G/Q/W, редкие D/V/R/N/F | синтетика из шрифтов + аугментации; проверить допустимые алфавиты форматов; class-balanced sampling |
| Полный экспорт 70k плашек долгий | линейное время; multiprocessing/кэш/прогресс; оценка до запуска; не экспонента |
| Синтетика не совпадает с реальными шрифтами | смешивать реальные + синтетику, валидировать только на реальных группах, сравнивать метрики |
| Больше модель → медленнее инференс | профайлинг char-инференса, int8, целевой бюджет latency; при необходимости ансамбль/TTA только если оправдан |
| Precision-first снижает recall | явная цель по stable precision, preview остаётся полезным; отдельные пороги preview/auto-capture |
| Нет field-test | явно зафиксировать ограничение; ручной sanity-check 20 RU без метрик; не принимать решения только по eval |
