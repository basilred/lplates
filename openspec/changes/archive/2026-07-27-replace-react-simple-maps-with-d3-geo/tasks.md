## 1. Create GeoMap component

- [x] 1.1 Create `src/components/RegionMap/GeoMap.tsx` — SVG-компонент на d3-geo: принимает GeoJSON features, projection, highlightedRegion, zoom, center; рендерит `<svg>` + `<g transform>` + `<path>` для каждого feature через `d3-geo.geoPath()`
- [x] 1.2 Добавить подсветку региона: `<path>` с классом `RegionMap-Geography_highlighted` для совпавшего feature
- [x] 1.3 Добавить пан через mouse drag (mousedown/mousemove/mouseup на SVG, обновление translate в transform)
- [x] 1.4 Добавить CSS для GeoMap — минимальные стили (ширина/высота SVG, cursor: grab/grabbing)

## 2. Update RegionMap

- [x] 2.1 Заменить импорты react-simple-maps на GeoMap в `RegionMap.tsx`
- [x] 2.2 Удалить неиспользуемые импорты ComposableMap/Geographies/Geography/ZoomableGroup
- [x] 2.3 Адаптировать JSX: заменить `<ComposableMap><ZoomableGroup><Geographies><Geography>` на `<GeoMap>`
- [x] 2.4 Убедиться, что кнопки зума (+/−/Reset) и их обработчики работают через пропсы GeoMap

## 3. Clean up dependencies

- [x] 3.1 Удалить `react-simple-maps` из `dependencies` в `package.json`
- [x] 3.2 Удалить `prop-types` из `dependencies` в `package.json`
- [x] 3.3 Удалить `@types/react-simple-maps` из `devDependencies` в `package.json`
- [x] 3.4 Удалить `.npmrc` (legacy-peer-deps больше не нужен)
- [x] 3.5 Запустить `npm install` для обновления lock-файла

## 4. Verify

- [x] 4.1 `npm run build` — production-сборка проходит без ошибок
- [x] 4.2 `npx tsc --noEmit` — TypeScript без ошибок
- [x] 4.3 `npm test` — все unit-тесты проходят
- [x] 4.4 `npm run test:e2e` — E2E-тесты карт (region-map.spec.ts) проходят во всех браузерах
- [x] 4.5 Визуальная проверка: карты регионов корректно отображаются, зум/пан работает, подсветка региона работает
