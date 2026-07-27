## ADDED Requirements

### Requirement: GeoMap SHALL render geographic regions as SVG paths using d3-geo
Компонент `GeoMap` SHALL принимать GeoJSON features и d3-geo projection, и отрисовывать каждый feature как `<path>` элемент с атрибутом `d`, сгенерированным через `d3-geo.geoPath()`.

#### Scenario: GeoMap renders features from GeoJSON
- **WHEN** GeoMap получает валидный GeoJSON FeatureCollection и projection
- **THEN** для каждого feature генерируется SVG `<path>` с корректным атрибутом `d`
- **AND** каждый path имеет CSS-класс `RegionMap-Geography`

### Requirement: Highlighted region SHALL receive a distinct CSS class
Если GeoMap получает проп `highlightedRegion`, соответствующий feature SHALL получить класс `RegionMap-Geography_highlighted`.

#### Scenario: Matching region is highlighted
- **WHEN** GeoMap получает `highlightedRegion="Moskva"` и GeoJSON содержит feature с `properties.name === "Moskva"`
- **THEN** соответствующий `<path>` имеет класс `RegionMap-Geography_highlighted`

#### Scenario: No matching region
- **WHEN** GeoMap получает `highlightedRegion="Unknown"` и ни один feature не совпадает
- **THEN** ни один `<path>` не имеет класса `RegionMap-Geography_highlighted`

### Requirement: GeoMap SHALL support zoom via SVG transform
Компонент SHALL применять `transform="translate(x,y) scale(k)"` на групповом элементе `<g>`, оборачивающем все paths. Zoom изменяется через кнопки +/- (уже существующие в RegionMap).

#### Scenario: Zoom in button scales the map
- **WHEN** пользователь нажимает кнопку "+" (zoom in)
- **THEN** scale-значение transform увеличивается в 1.2 раза
- **AND** scale не превышает максимальное значение 5

#### Scenario: Zoom out button scales the map
- **WHEN** пользователь нажимает кнопку "−" (zoom out)
- **THEN** scale-значение transform уменьшается в 1/1.2 раза
- **AND** scale не опускается ниже 0.2

#### Scenario: Reset zoom restores default scale
- **WHEN** пользователь нажимает кнопку "Reset"
- **THEN** scale возвращается к 1
- **AND** translate сбрасывается к (0, 0)

### Requirement: GeoMap SHALL support pan via mouse drag
Компонент SHALL поддерживать панорамирование карты через перетаскивание мыши (mousedown → mousemove → mouseup), изменяя translate-компоненту SVG transform.

#### Scenario: Mouse drag pans the map
- **WHEN** пользователь зажимает левую кнопку мыши на SVG и перемещает курсор
- **THEN** translate смещается пропорционально движению мыши
- **AND** после mouseup translate сохраняет новое положение

### Requirement: Build SHALL succeed without react-simple-maps
Production-сборка `npm run build` SHALL проходить без ошибок после удаления `react-simple-maps` и `prop-types` из зависимостей.

#### Scenario: Production build passes
- **WHEN** выполняется `npm run build`
- **THEN** сборка завершается успешно с кодом 0
- **AND** в логах нет ошибок о неразрешённых импортах `prop-types`
