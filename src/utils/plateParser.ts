import { getHypotheses, normalizePlateText, parsePlateRegion, type CountryHypothesis } from './plateFormats';

export interface IParsedCodes {
  ru?: string[];
  ua?: string[];
  cz?: string[];
  by?: string[];
  de?: string[];
  generic: string[];
}

/**
 * Normalizes input and extracts potential regional codes via the shared TS
 * format registry (single source of truth with the OCR/benchmark rules).
 */
export function parsePlate(input: string): IParsedCodes {
  const raw = input.trim().toUpperCase().replace(/[\s-]/g, '');
  const standardized = normalizePlateText(input);
  const results: IParsedCodes = {
    generic: Array.from(new Set([raw, standardized])),
  };

  const resultMap = results as unknown as Record<string, string[] | undefined>;
  for (const hypothesis of getHypotheses(standardized)) {
    const code = parsePlateRegion(standardized, hypothesis.country);
    if (code) resultMap[hypothesis.country] = [code];
  }
  return results;
}

export const getCountryOrder = (hypotheses?: CountryHypothesis[]): string[] =>
  Array.from(new Set((hypotheses ?? []).map((item) => item.country)));

// Keep the type import referenced in declaration output for consumers.
export type { CountryHypothesis };
