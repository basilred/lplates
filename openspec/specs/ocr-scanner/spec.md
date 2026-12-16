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
The segmented or fallback OCR input SHALL remain a supported image for the existing Tesseract path and SHALL NOT change the RU-only regex, consensus buffer, capture flow, or test hooks.

#### Scenario: Existing recognition path consumes stage 2 input
- **WHEN** the preprocessor returns a prepared ImageData strip
- **THEN** `useOCR` SHALL pass it to the existing Tesseract worker without changing consensus or capture behavior

#### Scenario: Empty frame still gated
- **WHEN** the ROI is uniform or lacks text-like contrast
- **THEN** the text gate SHALL still skip OCR and emit no recognition call
