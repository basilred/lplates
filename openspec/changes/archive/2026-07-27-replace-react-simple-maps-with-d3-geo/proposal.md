## Why

`react-simple-maps@3.0.0` не поддерживает React 19 (peerDeps: `^16.8.0 || 17.x || 18.x`), что вызывает падение production-сборки из-за неразрешённого импорта `prop-types`. Сейчас конфликт обходится через `.npmrc` с `legacy-peer-deps=true`, но это временный костыль, который не спасает от ошибки сборки. Проект уже содержит `d3-geo` и `topojson-client` — всё необходимое для рендеринга карт без внешней библиотеки.

## What Changes

- **BREAKING**: Удалить `react-simple-maps` из зависимостей
- Удалить `prop-types` из зависимостей (был нужен только для react-simple-maps)
- Удалить `.npmrc` с `legacy-peer-deps=true`
- Написать кастомный компонент карты `<GeoMap>` на основе `d3-geo` + `topojson-client`
- Заменить `<RegionMap>` — использовать `<GeoMap>` вместо ComposableMap/Geographies/Geography/ZoomableGroup
- Сохранить 100% существующего поведения: зум, пан, подсветка региона, fitExtent

## Capabilities

### New Capabilities
- `custom-map-rendering`: рендеринг географических карт на чистом d3-geo + topojson-client, без react-simple-maps. Включает SVG-пути регионов, зум/пан мышью и кнопками, подсветку выбранного региона.

### Modified Capabilities
- `dependency-hygiene`: `prop-types` теперь будет действительно удалён (ранее не мог быть удалён из-за react-simple-maps). Сценарий «prop-types is unused» станет выполнимым.

## Impact

| Слой | Что затронуто |
|------|--------------|
| `src/components/RegionMap/` | Полная замена внутренней реализации |
| `src/components/List/` | Без изменений (ленивая загрузка RegionMap сохраняется) |
| `package.json` | Удалены `react-simple-maps`, `prop-types`, `@types/react-simple-maps` |
| `.npmrc` | Удалён (legacy-peer-deps больше не нужен) |
| `vite.config.ts` | Без изменений (PWA-конфиг не затрагивается) |
| Сборка | `npm run build` должен проходить без ошибок |
