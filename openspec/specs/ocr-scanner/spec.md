# ocr-scanner Specification

## Purpose

Defines how the camera scanner prepares the viewfinder-guided license plate region for recognition and preserves the existing capture flow without a full-frame computer-vision dependency.

## Requirements

### Requirement: Scanner SHALL extract the viewfinder ROI
The scanner SHALL process only the camera region covered by the on-screen viewfinder with aspect ratio 520:112, mapping coordinates through `object-fit: cover`. Content outside the viewfinder SHALL be ignored. If the source video already has 520:112 aspect ratio, the whole frame SHALL be used as ROI.

#### Scenario: Crop follows the viewfinder on a 16:9 camera feed
- **WHEN** the video has a 16:9 frame and the centered viewfinder has aspect ratio 520:112
- **THEN** the processed region SHALL correspond to the source pixels rendered under the viewfinder
- **AND** pixels outside that region SHALL NOT affect OCR

#### Scenario: A 520:112 fixture is processed as the whole frame
- **WHEN** the camera video itself has resolution 520:112 and the viewfinder covers the frame center
- **THEN** the canonical ROI SHALL represent the full input frame without extra horizontal or vertical cropping

### Requirement: Scanner SHALL preprocess the ROI and gate empty frames
The scanner SHALL normalize the extracted ROI to a canonical 520:112 image, apply grayscale and contrast/threshold preparation, and skip OCR when the frame lacks detectable text-like contrast.

#### Scenario: Frame with plate text is passed to OCR
- **WHEN** the ROI contains high-contrast character-like strokes
- **THEN** the preprocessor SHALL produce a prepared 520:112 frame for the OCR recognizer

#### Scenario: Empty frame is skipped
- **WHEN** the ROI is uniform or has no text-like contrast
- **THEN** the text gate SHALL reject the frame
- **AND** the OCR recognizer SHALL NOT be invoked for that frame

### Requirement: Scanner SHALL preserve the existing capture and recognition flow
Stage 1 SHALL keep the current RU-format recognition, consensus buffering, auto-capture, manual capture, camera error state, and test capture hook behavior.

#### Scenario: Stable consensus auto-captures the plate
- **WHEN** OCR produces the same accepted plate in consecutive processed frames
- **THEN** the scanner SHALL report a stable result and auto-capture it as before

#### Scenario: Manual capture uses the latest result
- **WHEN** a user presses manual capture while a preview or stable result exists
- **THEN** the scanner SHALL pass the latest recognized text to the lookup input

### Requirement: Scanner SHALL run without OpenCV.js
The scanner SHALL NOT load OpenCV.js or request `/libs/opencv.js` for camera processing; preprocessing SHALL be implemented in TypeScript using browser canvas/image APIs.

#### Scenario: Scanner works with OpenCV asset unavailable
- **WHEN** the app loads and `/libs/opencv.js` is blocked or absent
- **THEN** the scanner overlay SHALL initialize and process camera frames without a runtime CV error

### Requirement: Development telemetry SHALL remain test-only
Per-frame OCR telemetry SHALL remain a development-only hook and SHALL NOT add runtime code or assets to the production bundle.

#### Scenario: Production build omits telemetry
- **WHEN** `npm run build` completes
- **THEN** the production bundle SHALL NOT contain the test result event hook
- **AND** the bundle size SHALL NOT grow from benchmark instrumentation

### Requirement: Scanner SHALL isolate the plate and segment characters for OCR
After fixed-ROI extraction, the scanner SHALL locate the main plate region inside the ROI, apply local adaptive thresholding, segment character-like components by projection, and assemble a canonical 520:112 white-background strip with dark characters. If isolation or segmentation is uncertain, it SHALL fall back to the prepared full ROI rather than dropping a valid frame.

#### Scenario: Plate on a dark background is isolated
- **WHEN** the ROI contains a light plate surrounded by a large dark area
- **THEN** the plate region SHALL be cropped around the light plate component before OCR
- **AND** the resulting OCR input SHALL have dark characters on a light background

#### Scenario: Characters are separated into a canonical strip
- **WHEN** the isolated plate contains separated character components
- **THEN** the preprocessor SHALL sort character boxes left to right and place normalized characters into a 520:112 strip with consistent padding

#### Scenario: Segmentation falls back safely
- **WHEN** fewer than four plausible character boxes are found
- **THEN** the preprocessor SHALL return the binarized prepared ROI as OCR input
- **AND** the frame SHALL NOT be rejected solely because segmentation failed

### Requirement: Segmentation SHALL preserve the complete character sequence
Plate preprocessing SHALL retain all plate characters, including smaller region digits, while removing frame/separator/country-band artifacts. A plate whose characters can be segmented SHALL NOT lose characters solely because of height/position filtering.

#### Scenario: Region digits are preserved
- **WHEN** a plate is split by a vertical divider between main part and region
- **THEN** the output glyph sequence SHALL include the region digits in left-to-right order
- **AND** the divider itself SHALL NOT appear as an extra glyph

#### Scenario: No partial stable string
- **WHEN** segmentation returns fewer plausible boxes than needed for a complete plate string
- **THEN** the result SHALL NOT become stable solely from the partial sequence

### Requirement: OCR strip SHALL remain compatible with existing recognition
The segmented or fallback OCR input SHALL expose normalized character glyphs to the mini-CNN path and SHALL preserve the consensus buffer, capture flow, and test hooks. The previous Tesseract worker dependency is removed.

#### Scenario: Existing recognition path consumes stage 2 input
- **WHEN** the preprocessor returns glyph boxes for a frame
- **THEN** `useOCR` SHALL pass normalized glyphs to the bundled mini-CNN and keep consensus/capture behavior

#### Scenario: Empty frame still gated
- **WHEN** the ROI is uniform or lacks text-like contrast
- **THEN** the text gate SHALL still skip recognition and emit no recognition call

### Requirement: Scanner SHALL recognize plate characters locally with a bundled mini-CNN
The scanner SHALL classify normalized character glyphs into 36 classes (`A–Z`, `0–9`) using a compact model shipped with the app. Recognition SHALL NOT load Tesseract or any model/worker from a CDN and SHALL work offline.

#### Scenario: Characters are recognized offline
- **WHEN** the scanner receives segmented character glyphs while external CDN requests are blocked
- **THEN** the mini-CNN SHALL produce a decoded plate string with per-character confidence without any network request
- **AND** no request to `cdn.jsdelivr.net` or Tesseract worker assets SHALL be made

#### Scenario: No segmentation boxes available
- **WHEN** character segmentation cannot produce at least four plausible glyph boxes after fallback attempts
- **THEN** the scanner SHALL report no preview for that frame instead of invoking Tesseract or throwing an error

### Requirement: Active country support SHALL exclude Germany until accuracy is acceptable
The scanner, format registry, lookup parser, benchmark corpus, and training/export pipeline SHALL support only RU, UA, BY, and CZ; DE plates SHALL NOT be accepted, evaluated, or used for training until a later explicit change.

#### Scenario: German format is rejected
- **WHEN** normalized text matches only the old German pattern (for example `BAB123`)
- **THEN** the format registry SHALL return no country hypothesis
- **AND** the scanner SHALL keep the result as preview and SHALL NOT auto-capture

#### Scenario: Corpus v2 excludes DE
- **WHEN** the Stage 0 corpus v2 manifest is inspected
- **THEN** no eval or train entry SHALL have country `de`
- **AND** the eval quotas SHALL be RU 80, UA 80, CZ 90, BY 30, negatives 20

### Requirement: Scanner SHALL rank supported country formats with a TypeScript registry
The scanner SHALL validate normalized plate text against declarative RU/UA/BY/CZ patterns and return ranked country hypotheses with confidence, using the same rules as the benchmark registry. German patterns SHALL NOT be active in this stage.

#### Scenario: Ukrainian plate example is ranked
- **WHEN** normalized text is `AA1122AX`
- **THEN** the highest-ranked hypothesis SHALL be `ua`

#### Scenario: Russian plate example is ranked
- **WHEN** normalized text is `A123BC77`
- **THEN** the highest-ranked hypothesis SHALL be `ru`

#### Scenario: Unsupported structure is rejected
- **WHEN** normalized text does not match any supported country pattern
- **THEN** the registry SHALL return an empty hypothesis list

### Requirement: Scanner SHALL decode using character probabilities and format constraints
Character recognition SHALL retain per-class probabilities for each glyph. Final decoding SHALL consider format-constrained candidates (RU/UA/BY/CZ) and common visual confusions instead of taking an unconstrained argmax only.

#### Scenario: Ambiguous glyph resolves to a valid format
- **WHEN** per-glyph probabilities contain a plausible visual confusion at a position where one alternative makes a valid supported format
- **THEN** the decoder SHALL prefer the valid format-constrained candidate when its sequence score is higher

#### Scenario: Invalid sequence does not become stable
- **WHEN** every decoded candidate fails all supported country patterns
- **THEN** the scanner SHALL keep the raw result as preview and SHALL NOT auto-capture

### Requirement: Scanner SHALL guard stable captures with confidence and validation
A stable capture SHALL require consensus over consecutive frames, sufficient recognition confidence, and at least one valid country-format hypothesis. Low-confidence or invalid strings MAY appear as preview but SHALL NOT become stable or trigger auto-capture.

#### Scenario: Low-confidence consensus is not stable
- **WHEN** consecutive frames produce the same string but confidence is below the configured threshold
- **THEN** the scanner SHALL keep the result as preview and SHALL NOT emit a stable result

#### Scenario: Valid confident consensus is stable
- **WHEN** consecutive frames produce the same string with sufficient confidence and a valid format hypothesis
- **THEN** the scanner SHALL report it as stable and allow auto-capture as before

### Requirement: Stable capture SHALL use calibrated precision-first confidence
Stable results SHALL require calibrated sequence confidence, agreement of the top country hypothesis across consensus frames, and a valid supported format. Thresholds SHALL be calibrated on a validation split, never tuned on the eval corpus.

#### Scenario: Uncertain result stays preview
- **WHEN** a candidate is below the calibrated confidence or margin threshold
- **THEN** it SHALL remain preview and SHALL NOT trigger auto-capture

#### Scenario: Confident valid result is stable
- **WHEN** consecutive frames agree on a valid supported plate with calibrated confidence above threshold
- **THEN** the scanner SHALL report stable and allow auto-capture

### Requirement: Scanner SHALL expose ranked country hypotheses with every capture
Recognition results and auto-capture SHALL carry the normalized plate text together with a ranked list of supported country hypotheses (country and confidence) and the best hypothesis. Manual capture SHALL expose the same context when available.

#### Scenario: Ukrainian plate exposes UA hypothesis
- **WHEN** the scanner recognizes `AA1122AX` with sufficient confidence
- **THEN** the result SHALL include the ranked hypotheses with `ua` first
- **AND** auto-capture SHALL pass that context to the app

#### Scenario: Stable consensus requires a valid top hypothesis
- **WHEN** consecutive frames produce the same text but no supported country hypothesis
- **THEN** the result SHALL remain preview and SHALL NOT auto-capture

### Requirement: LookupPanel SHALL use the shared TS format registry and OCR context
The lookup parser SHALL use the same declarative TS registry as OCR (RU/UA/BY/CZ) instead of a duplicated regex table. When an OCR country context is present, matching results SHALL be prioritized/filtered by the ranked hypotheses, while direct manual input SHALL remain country-agnostic.

#### Scenario: OCR context prioritizes the matching country dataset
- **WHEN** `LookupPanel` receives a captured Ukrainian plate with `ua` as the top hypothesis
- **THEN** Ukrainian region results SHALL be ranked before results from other countries
- **AND** manual typing of the same plate SHALL still resolve through the generic parser

#### Scenario: Unknown or unsupported country hypothesis is harmless
- **WHEN** the captured plate matches an unsupported format (e.g. old DE)
- **THEN** the text SHALL still be placed in the lookup input and no error SHALL be thrown
