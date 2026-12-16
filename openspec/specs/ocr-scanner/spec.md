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
