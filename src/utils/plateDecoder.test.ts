import { describe, it, expect } from 'vitest';
import { CHAR_CLASSES } from '../models/charMiniCnnModel';
import type { CharRecognition } from './charMiniCnn';
import { decodeRecognitionSequence } from './plateDecoder';

const makeChar = (char: string, confidence = 0.85, alt?: [string, number]): CharRecognition => {
  const probabilities = new Float32Array(CHAR_CLASSES.length);
  const count = CHAR_CLASSES.length;
  const spread = Math.max(0, 1 - confidence - (alt ? alt[1] : 0)) / (count - 1);
  probabilities.fill(spread);
  const index = CHAR_CLASSES.indexOf(char);
  probabilities[index] = confidence;
  if (alt) {
    const altIndex = CHAR_CLASSES.indexOf(alt[0]);
    probabilities[altIndex] = alt[1];
  }
  const total = Array.from(probabilities).reduce((sum, value) => sum + value, 0);
  for (let i = 0; i < probabilities.length; i++) probabilities[i] /= total;
  return {
    classId: index,
    char,
    confidence,
    probabilities,
  };
};

const sequence = (text: string, overrides: Record<number, [string, number, string?]> = {}) =>
  text.split('').map((char, index) => {
    const override = overrides[index];
    if (override) {
      const [top, prob, alt] = override;
      return makeChar(top, prob, alt ? [alt, Math.min(prob, 0.4)] : undefined);
    }
    return makeChar(char);
  });

describe('plateDecoder', () => {
  it('decodes a clean Russian plate', () => {
    const result = decodeRecognitionSequence(sequence('A123BC77'));
    expect(result.text).toBe('A123BC77');
    expect(result.country).toBe('ru');
    expect(result.confidence).toBeGreaterThan(0.7);
    expect(result.glyphCount).toBe(8);
  });

  it('resolves a visual confusion using the format constraint', () => {
    const chars = sequence('A123BC7O', {
      7: ['O', 0.5, '0'],
    });
    const result = decodeRecognitionSequence(chars);
    expect(result.text).toBe('A123BC70');
    expect(result.country).toBe('ru');
    expect(result.rawText).toBe('A123BC7O');
  });

  it('recovers a visually confusable digit even when its raw probability is tiny', () => {
    const chars = sequence('A123BC77', {
      7: ['O', 0.9],
    });
    const result = decodeRecognitionSequence(chars);
    expect(result.text).toBe('A123BC70');
    expect(result.country).toBe('ru');
    expect(result.rawText).toBe('A123BC7O');
    expect(result.minConfidence).toBeLessThan(0.05);
    expect(result.confidence).toBeLessThan(0.8);
  });

  it('removes an extra separator glyph to obtain a valid plate', () => {
    const chars = sequence('A139BEI196');
    const result = decodeRecognitionSequence(chars);
    expect(result.text).toBe('A139BE196');
    expect(result.country).toBe('ru');
  });

  it('rejects unsupported German format', () => {
    const result = decodeRecognitionSequence(sequence('BAB123'));
    expect(result.text).toBe('BAB123');
    expect(result.country).toBeUndefined();
    expect(result.hypotheses).toEqual([]);
    expect(result.alternatives).toEqual([]);
  });

  it('decodes Ukrainian plate with country hypothesis', () => {
    const result = decodeRecognitionSequence(sequence('AA1122AX'));
    expect(result.text).toBe('AA1122AX');
    expect(result.country).toBe('ua');
    expect(result.hypotheses[0]?.country).toBe('ua');
  });
});
