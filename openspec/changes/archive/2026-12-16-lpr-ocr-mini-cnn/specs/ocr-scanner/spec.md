# Spec Delta

## ADDED Requirements

### Requirement: Scanner SHALL recognize plate characters locally with a bundled mini-CNN
The scanner SHALL classify normalized character glyphs into 36 classes (`A–Z`, `0–9`) using a compact model shipped with the app. Recognition SHALL NOT load Tesseract or any model/worker from a CDN and SHALL work offline.

#### Scenario: Characters are recognized offline
- **WHEN** the scanner receives segmented character glyphs while external CDN requests are blocked
- **THEN** the mini-CNN SHALL produce a decoded plate string with per-character confidence without any network request
- **AND** no request to `cdn.jsdelivr.net` or Tesseract worker assets SHALL be made

#### Scenario: No segmentation boxes available
- **WHEN** character segmentation cannot produce at least four plausible glyph boxes after fallback attempts
- **THEN** the scanner SHALL report no preview for that frame instead of invoking Tesseract or throwing an error

### Requirement: Scanner SHALL rank supported country formats with a TypeScript registry
The scanner SHALL validate normalized plate text against declarative RU/UA/BY/DE/CZ patterns and return ranked country hypotheses with confidence, using the same rules as the benchmark registry.

#### Scenario: Ukrainian plate example is ranked
- **WHEN** normalized text is `AA1122AX`
- **THEN** the highest-ranked hypothesis SHALL be `ua`

#### Scenario: Russian plate example is ranked
- **WHEN** normalized text is `A123BC77`
- **THEN** the highest-ranked hypothesis SHALL be `ru`

#### Scenario: Unsupported structure is rejected
- **WHEN** normalized text does not match any supported country pattern
- **THEN** the registry SHALL return an empty hypothesis list

### Requirement: Scanner SHALL guard stable captures with confidence and validation
A stable capture SHALL require consensus over consecutive frames, sufficient recognition confidence, and at least one valid country-format hypothesis. Low-confidence or invalid strings MAY appear as preview but SHALL NOT become stable or trigger auto-capture.

#### Scenario: Low-confidence consensus is not stable
- **WHEN** consecutive frames produce the same string but confidence is below the configured threshold
- **THEN** the scanner SHALL keep the result as preview and SHALL NOT emit a stable result

#### Scenario: Valid confident consensus is stable
- **WHEN** consecutive frames produce the same string with sufficient confidence and a valid format hypothesis
- **THEN** the scanner SHALL report it as stable and allow auto-capture as before

## MODIFIED Requirements

### Requirement: OCR strip SHALL remain compatible with existing recognition
The segmented or fallback OCR input SHALL expose normalized character glyphs to the mini-CNN path and SHALL preserve the consensus buffer, capture flow, and test hooks. The previous Tesseract worker dependency is removed.

#### Scenario: Existing recognition path consumes stage 2 input
- **WHEN** the preprocessor returns glyph boxes for a frame
- **THEN** `useOCR` SHALL pass normalized glyphs to the bundled mini-CNN and keep consensus/capture behavior

#### Scenario: Empty frame still gated
- **WHEN** the ROI is uniform or lacks text-like contrast
- **THEN** the text gate SHALL still skip recognition and emit no recognition call
