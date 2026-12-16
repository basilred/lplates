# Tasks

## 1. Очистка ассетов и сборки

- [x] 1.1 Удалить `public/models/char_classifier`, `public/.DS_Store` и `scripts/download-libs.js`; подтвердить отсутствие ссылок на `download-libs` и `char_classifier` в `package.json`, `index.html`, `src/` и конфиге
- [x] 1.2 Убрать вызовы `download-libs.js` из `package.json` (`dev`, `dev:https`, `build`, `postinstall`) и актуализировать `.gitignore` (убрать правила `public/libs`/`public/models`, добавить `.DS_Store`); подтвердить, что версия приложения не изменилась

## 2. Документация и проверки

- [x] 2.1 Обновить `README.md` (структура/скрипты) и `bench/README.md` (статус этапа 5/очищенная сборка); подтвердить, что инструкции соответствуют `package.json`
- [x] 2.2 Проверить `npm test`, `npm run build`, отсутствие старых моделей/OpenCV/Tesseract/bench-артефактов в `dist` и размер `dist` < 1 МБ; прогнать e2e `camera-scanner.spec.ts` и `openspec validate lpr-bundle-cleanup --strict`

## Workflow follow-up

- Commit cleanup without bumping version/release; archive after review.
