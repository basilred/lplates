# Spec Delta

## ADDED Requirements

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

### Requirement: Segmentation SHALL preserve the complete character sequence
Plate preprocessing SHALL retain all plate characters, including smaller region digits, while removing frame/separator/country-band artifacts. A plate whose characters can be segmented SHALL NOT lose characters solely because of height/position filtering.

#### Scenario: Region digits are preserved
- **WHEN** a plate is split by a vertical divider between main part and region
- **THEN** the output glyph sequence SHALL include the region digits in left-to-right order
- **AND** the divider itself SHALL NOT appear as an extra glyph

#### Scenario: No partial stable string
- **WHEN** segmentation returns fewer plausible boxes than needed for a complete plate string
- **THEN** the result SHALL NOT become stable solely from the partial sequence

### Requirement: Scanner SHALL decode using character probabilities and format constraints
Character recognition SHALL retain per-class probabilities for each glyph. Final decoding SHALL consider format-constrained candidates (RU/UA/BY/CZ) and common visual confusions instead of taking an unconstrained argmax only.

#### Scenario: Ambiguous glyph resolves to a valid format
- **WHEN** per-glyph probabilities contain a plausible visual confusion at a position where one alternative makes a valid supported format
- **THEN** the decoder SHALL prefer the valid format-constrained candidate when its sequence score is higher

#### Scenario: Invalid sequence does not become stable
- **WHEN** every decoded candidate fails all supported country patterns
- **THEN** the scanner SHALL keep the raw result as preview and SHALL NOT auto-capture

### Requirement: Stable capture SHALL use calibrated precision-first confidence
Stable results SHALL require calibrated sequence confidence, agreement of the top country hypothesis across consensus frames, and a valid supported format. Thresholds SHALL be calibrated on a validation split, never tuned on the eval corpus.

#### Scenario: Uncertain result stays preview
- **WHEN** a candidate is below the calibrated confidence or margin threshold
- **THEN** it SHALL remain preview and SHALL NOT trigger auto-capture

#### Scenario: Confident valid result is stable
- **WHEN** consecutive frames agree on a valid supported plate with calibrated confidence above threshold
- **THEN** the scanner SHALL report stable and allow auto-capture

## MODIFIED Requirements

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

### Requirement: LookupPanel SHALL use the shared TS format registry and OCR context
The lookup parser SHALL use the same declarative TS registry as OCR (RU/UA/BY/CZ) instead of a duplicated regex table. When an OCR country context is present, matching results SHALL be prioritized/filtered by the ranked hypotheses, while direct manual input SHALL remain country-agnostic.

#### Scenario: OCR context prioritizes the matching country dataset
- **WHEN** `LookupPanel` receives a captured Ukrainian plate with `ua` as the top hypothesis
- **THEN** Ukrainian region results SHALL be ranked before results from other countries
- **AND** manual typing of the same plate SHALL still resolve through the generic parser

#### Scenario: Unknown or unsupported country hypothesis is harmless
- **WHEN** the captured plate matches an unsupported format (e.g. old DE)
- **THEN** the text SHALL still be placed in the lookup input and no error SHALL be thrown
