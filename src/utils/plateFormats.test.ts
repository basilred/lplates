import { describe, it, expect } from 'vitest';
import { classifyPlate, getHypotheses, isSupportedPlate, normalizePlateText, parsePlateRegion } from './plateFormats';

describe('plateFormats', () => {
  it('ranks task examples for RU/UA/BY/CZ and rejects retired DE', () => {
    expect(classifyPlate('AA1122AX')?.country).toBe('ua');
    expect(classifyPlate('A123BC77')?.country).toBe('ru');
    expect(classifyPlate('1234AB7')?.country).toBe('by');
    expect(classifyPlate('1A23456')?.country).toBe('cz');
    expect(classifyPlate('BAB123')).toBeNull();
  });

  it('supports legacy UA format and normalized Cyrillic lookalikes', () => {
    expect(classifyPlate('00093XM')?.country).toBe('ua');
    expect(normalizePlateText('А 123 ВС 77')).toBe('A123BC77');
    expect(isSupportedPlate('not-a-plate')).toBe(false);
    expect(getHypotheses('')).toEqual([]);
  });

  it('parses region codes with the benchmark rules', () => {
    expect(parsePlateRegion('AA1122AX', 'ua')).toBe('AA');
    expect(parsePlateRegion('A123BC77', 'ru')).toBe('77');
    expect(parsePlateRegion('1234AB-7', 'by')).toBe('7');
    expect(parsePlateRegion('1A2 3456', 'cz')).toBe('A');
    expect(parsePlateRegion('BAB123', 'de')).toBeNull();
    expect(classifyPlate('BAB123')).toBeNull();
  });
});
