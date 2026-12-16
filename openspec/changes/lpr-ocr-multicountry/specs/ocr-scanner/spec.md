# Spec Delta

## ADDED Requirements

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
The lookup parser SHALL use the same declarative TS registry as OCR (RU/UA/BY/CZ/DE) instead of a duplicated regex table. When an OCR country context is present, matching results SHALL be prioritized/filtered by the ranked hypotheses, while direct manual input SHALL remain country-agnostic. A supported country without regional dataset (DE) SHALL not break the lookup flow.

#### Scenario: OCR context prioritizes the matching country dataset
- **WHEN** `LookupPanel` receives a captured Ukrainian plate with `ua` as the top hypothesis
- **THEN** Ukrainian region results SHALL be ranked before results from other countries
- **AND** manual typing of the same plate SHALL still resolve through the generic parser

#### Scenario: Unknown or unsupported country hypothesis is harmless
- **WHEN** the captured plate matches a supported format with no regional dataset (e.g. DE)
- **THEN** the text SHALL still be placed in the lookup input and no error SHALL be thrown
