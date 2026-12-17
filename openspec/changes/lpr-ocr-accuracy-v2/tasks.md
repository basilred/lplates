# Tasks

## 1. Удаление DE и corpus v2

- [ ] 1.1 Удалить DE из `bench/formats.yaml`, сгенерировать `plateFormatsData.ts`, убрать DE из `plateFormats.ts`/`plateParser.ts`/тестов/README/LPR_ARCHITECTURE; EU-источник ограничить CZ; подтвердить unit-тестами, что DE-строки не дают гипотез
- [ ] 1.2 Обновить `bench/corpus.yaml` до `version: v2` (RU 80, UA 80, CZ 90, BY 30, negatives 20), пересобрать corpus v2 (`--split all`) с train-пулом без DE; подтвердить counts, отсутствие `de`, детерминизм `manifestSha256`
- [ ] 1.3 Настроить `metrics.py`/`e2e/bench/run.spec.ts` на corpus v2 и `bench/results/v2/` (сохранив v1-отчёты); прогнать baseline v2 текущей моделью и сохранить `bench/results/v2/BASELINE.json`/`HISTORY.md`; подтвердить валидный manifest v2

## 2. Сегментация и charset v2

- [ ] 2.1 Исправить сегментацию в `roiPreprocessor.ts`: сохранять регион/маленькие глифы, исключать разделитель/рамку/шум, выбрать лучший вариант покрытия; подтвердить unit-тестами (включая кейс `ru-0001`/синтетику) и ростом доли успешных плашек при экспорте
- [ ] 2.2 Обновить `scripts/ocr/export_charset.py` под train v2 (без DE): полный/сбалансированный экспорт с прогрессом, salted group split, отчёт class counts/доли успешных плашек; подтвердить запуском на выборке и затем на полном пуле
- [ ] 2.3 Добавить `scripts/ocr/generate_synthetic_glyphs.py` с несколькими шрифтами/аугментациями и добить отсутствующие/редкие классы (G,Q,W,D,V,R,N,F и др.) без DE-данных; подтвердить покрытие всех 36 классов и визуальной проверкой примеров

## 3. mini-CNN v2 и калибровка

- [ ] 3.1 Расширить архитектуру/тренер `scripts/ocr/train_mini_cnn.py`: 3–4 conv-блока, аугментации, label smoothing, schedule, early stopping по group-val, экспорт int8 весов и метаданных/версии; подтвердить val accuracy, quantized accuracy, размер и прогресс
- [ ] 3.2 Добавить отчёт по классам: per-class accuracy, confusion matrix, распределение ошибок; при необходимости temperature scaling/калибровку вероятностей на val; сохранить stats/артефакты в `src/models/`
- [ ] 3.3 Обновить `src/utils/charMiniCnn.ts` и тесты под новую модель: вернуть/сохранять полные вероятности, top-k, версию модели; подтвердить детерминизм, softmax и совпадение с Python на контрольных глифах

## 4. Декодирование и precision-first guard

- [ ] 4.1 Реализовать `src/utils/plateDecoder.ts`: beam/constrained decoding по RU/UA/BY/CZ, удаление шумовых глифов, визуальные замены, confidence/margin/alternatives; подтвердить unit-тестами (валидный формат, невалидный, DE rejected, разные страны)
- [ ] 4.2 Интегрировать декодер в `useOCR`: заменить argmax+resolvePlateText, хранить гипотезы/калиброванные confidence в консенсусе, precision-first stable guard; подтвердить unit/e2e-тестами и сохранением `false-stable = 0`
- [ ] 4.3 Откалибровать пороги stable/capture на validation split (не eval), зафиксировать precision-recall кривую и обновить `bench/thresholds.yaml`/конфиг OCR; подтвердить отсутствие тюнинга на eval

## 5. Метрики, стенд и документация

- [ ] 5.1 Расширить метрики/раннер: `glyphCountMatchRate` (или эквивалент), сохранение country/confidence, отчёт по char accuracy/confusion из тренера; покрыть unit-тестами
- [ ] 5.2 Обновить `bench/README.md`, `LPR_ARCHITECTURE.md`, `README.md`: DE убран, corpus v2/baseline, mini-CNN v2, синтетика, декодер, precision-first, field-test пропущен (≤20 RU только ручной sanity-check)
- [ ] 5.3 Прогнать полный eval v2 текущей моделью (baseline v2) и улучшенной (`--pipeline-id ts-mini-cnn-v2 --stage 6 --label accuracy-v2`), сохранить отчёты и сравнить; проверить exact-match, stable precision, wrong-stable, false-stable, latency и glyph-rate
- [ ] 5.4 Интеграционная проверка: `npm test`, `npm run build` (бюджет dist/нет лишних артефактов), e2e сканера/поиска, Python unit-тесты, `openspec validate lpr-ocr-accuracy-v2 --strict`; версия/релизные файлы не меняются

## Workflow follow-up

- Review accuracy-v2 report (exact-match, stable precision, wrong-stable, false-stable, latency sample size, glyph count) before archiving.
- Do not bump version/release inside this change; archive after acceptance.
