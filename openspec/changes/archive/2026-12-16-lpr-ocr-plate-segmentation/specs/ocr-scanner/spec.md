# Spec Delta

## ADDED Requirements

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
