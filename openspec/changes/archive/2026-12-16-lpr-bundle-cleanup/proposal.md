# Proposal

## Why

После замены OpenCV.js и Tesseract локальной mini-CNN в `dist` всё ещё попадают
старые мёртвые модели `public/models/char_classifier` (~4.6 МБ, ~82% текущего
`dist`), а `scripts/download-libs.js` продолжает скачивать их при
`npm install`/`npm run build`. Это лишний вес PWA/деплоя, лишняя сетевая
зависимость и мусор в сборке.

## What Changes

- Удалить старые `public/models/char_classifier` и локальный `public/.DS_Store`.
- Удалить `scripts/download-libs.js` и вызовы из `package.json` (`dev`, `dev:https`, `build`, `postinstall`).
- Убрать мёртвые правила `.gitignore` для `public/libs`/`public/models`, добавить `.DS_Store`.
- Обновить документацию (`README.md`, `bench/README.md`) под очищенную сборку.
- Проверить, что `dist` уменьшился с ~5.6 МБ до ~0.8 МБ и не содержит старых моделей, OpenCV, Tesseract или bench-артефактов; тесты и e2e проходят.

## Capabilities

Не меняются: change не затрагивает поведение продукта, только мёртвые ассеты и шаги сборки. В `.openspec.yaml` установлен `skip_specs: true`.

## Impact

| Слой | Что затронуто |
|---|---|
| `public/models/` | удаление старых неиспользуемых моделей (4.6 МБ) |
| `scripts/download-libs.js` | удаление скрипта загрузки мёртвых ассетов |
| `package.json` | удаление вызовов download-libs из dev/build/postinstall (версия не меняется) |
| `.gitignore`, `README.md`, `bench/README.md` | актуализация |
| `dist` / PWA | уменьшение размера сборки и precache |
