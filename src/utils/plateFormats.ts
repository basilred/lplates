import { PLATE_FORMAT_CONFIG } from './plateFormatsData';

export interface CountryHypothesis {
  country: string;
  confidence: number;
  priority: number;
}

interface CompiledCountry {
  country: string;
  name: string;
  priority: number;
  confidence: number;
  minLength?: number;
  maxLength?: number;
  patterns: RegExp[];
}

const CYRILLIC_TO_LATIN: Record<string, string> = {
  А: 'A', В: 'B', Е: 'E', І: 'I', К: 'K', М: 'M', Н: 'H',
  О: 'O', Р: 'P', С: 'C', Т: 'T', У: 'Y', Х: 'X',
};

export const normalizePlateText = (text: string): string => {
  if (!text) return '';
  let mapped = '';
  for (const char of text.trim().toUpperCase()) {
    mapped += CYRILLIC_TO_LATIN[char] ?? char;
  }
  return mapped.replace(/[^A-Z0-9]/g, '');
};

const compiled: CompiledCountry[] = Object.entries(PLATE_FORMAT_CONFIG.countries).map(
  ([country, spec]) => ({
    country,
    name: spec.name,
    priority: spec.priority,
    confidence: spec.confidence,
    minLength: spec.minLength,
    maxLength: spec.maxLength,
    patterns: spec.patterns.map((pattern) => new RegExp(pattern)),
  })
);

const COUNTRY_ORDER = [...compiled].sort(
  (a, b) => b.confidence - a.confidence || a.priority - b.priority || a.country.localeCompare(b.country)
);

export const getHypotheses = (text: string): CountryHypothesis[] => {
  const normalized = normalizePlateText(text);
  if (!normalized) return [];
  const found: CountryHypothesis[] = [];
  for (const entry of COUNTRY_ORDER) {
    if (entry.minLength !== undefined && normalized.length < entry.minLength) continue;
    if (entry.maxLength !== undefined && normalized.length > entry.maxLength) continue;
    if (entry.patterns.some((pattern) => pattern.test(normalized))) {
      found.push({
        country: entry.country,
        confidence: entry.confidence,
        priority: entry.priority,
      });
    }
  }
  return found.sort(
    (a, b) => b.confidence - a.confidence || a.priority - b.priority || a.country.localeCompare(b.country)
  );
};

export const classifyPlate = (text: string): CountryHypothesis | null =>
  getHypotheses(text)[0] ?? null;

export const isSupportedPlate = (text: string): boolean => getHypotheses(text).length > 0;

export const parsePlateRegion = (text: string, country: string): string | null => {
  const normalized = normalizePlateText(text);
  if (country === 'ru') {
    const patterns = [
      /^[ABEKMHOPCTYX]\d{3}[ABEKMHOPCTYX]{2}(\d{2,3})$/,
      /^[ABEKMHOPCTYX]{2}\d{4}(\d{2,3})$/,
      /^\d{4}[ABEKMHOPCTYX]{2}(\d{2,3})$/,
      /^[ABEKMHOPCTYX]{2}\d{3}(\d{2})$/,
      /^[ABEKMHOPCTYX]\d{4}(\d{2})$/,
      /^[ABEKMHOPCTYX]{2}\d{3}[ABEKMHOPCTYX](\d{2})$/,
    ];
    for (const pattern of patterns) {
      const match = normalized.match(pattern);
      if (match) return match[1];
    }
    return null;
  }
  if (country === 'ua') {
    const match = normalized.match(/^[A-Z]{2}\d{4}[A-Z]{2}$/);
    if (match) return normalized.slice(0, 2);
    const legacy = normalized.match(/^\d{5}([A-Z]{2})$/);
    return legacy ? legacy[1] : null;
  }
  if (country === 'cz') {
    const match = normalized.match(/^\d([A-Z])[\dA-Z]\d{4}$/);
    return match ? match[1] : null;
  }
  if (country === 'by') {
    const match = normalized.match(/^(\d{4}[A-Z]{2}|[A-Z]{2}\d{4})(\d)$/);
    return match ? match[2] : null;
  }
  return null;
};

export interface PlateCaptureContext {
  country?: string;
  hypotheses: CountryHypothesis[];
}

export const prioritizeCountries = (
  hypotheses?: ReadonlyArray<Pick<CountryHypothesis, 'country'>>
): string[] => Array.from(new Set((hypotheses ?? []).map((item) => item.country)));

export const SUPPORTED_FORMAT_COUNTRIES = compiled.map((entry) => entry.country);
