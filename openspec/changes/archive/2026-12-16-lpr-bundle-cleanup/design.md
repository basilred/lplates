# Design

## Context

Mini-CNN этапа 3 использует только собственные веса в `src/models/charMiniCnnModel.ts` (37.5 КБ), которые попадают в JS-bundle. Каталог `public/models/char_classifier` и `scripts/download-libs.js` остались от старого пайплайна и больше не используются. `public/.DS_Store` попал в `dist`.

## Decisions

### 1. Полное удаление мёртвого загрузчика и ассетов
Удаляем `scripts/download-libs.js` и каталог `public/models`; `package.json` больше не вызывает загрузчик в `dev`, `dev:https`, `build`, `postinstall`. Сборка и установка становятся полностью офлайн без скачивания 4.6 МБ мусора. Версия приложения и публичные скрипты (`preview`, `deploy`, тесты) не меняются.

### 2. Чистка PWA/dist
Vite копирует `public/` в `dist/`; после удаления `public/models` и `.DS_Store` в `dist` остаются только небольшие реальные ассеты (`pwa-icon.png`, `og-image.webp`, `robots.txt`), JS/CSS/SW и манифест. Целевой размер `dist` — менее 1 МБ. `vite.config.ts` менять не требуется.

### 3. Проверка
Проверяем отсутствие ссылок на `download-libs`, `char_classifier`, `/libs/opencv.js` и Tesseract CDN в исходниках/сборке; запускаем `npm test`, `npm run build`, e2e сканера, Python-тесты и `openspec validate lpr-bundle-cleanup --strict`.

## Risks / Trade-offs

| Риск | Митигация |
|---|---|
| На старых клонах остался локальный `public/models` | каталог в `.gitignore`/удаляется локально; сборка не ссылается на него |
| Удаление `postinstall` меняет поведение `npm install` | внешние ассеты больше не нужны; проверить чистым `npm ci`/сборкой |
| PWA precache потеряет что-то нужное | сверить precache entries (`vite build` output) и список файлов `dist` |
