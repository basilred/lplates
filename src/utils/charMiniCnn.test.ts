import { describe, it, expect } from 'vitest';
import { CHAR_CLASSES, MINI_CNN_META } from '../models/charMiniCnnModel';
import { CHAR_MINI_CNN_PARITY } from '../models/charMiniCnnParity';
import { getTopClasses, recognizeGlyph, recognizeGlyphs } from './charMiniCnn';
import type { Glyph } from './roiPreprocessor';

const blank = () => new Float32Array(32 * 32);
const withBar = () => {
  const pixels = new Float32Array(32 * 32);
  for (let y = 5; y < 27; y++) {
    for (let x = 13; x < 19; x++) pixels[y * 32 + x] = 1;
  }
  return pixels;
};

describe('charMiniCnn', () => {
  it('exports 36 classes and compact metadata', () => {
    expect(CHAR_CLASSES).toBe('0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ');
    expect(MINI_CNN_META.imageSize).toBe(32);
    expect(MINI_CNN_META.classes).toBe(CHAR_CLASSES);
  });

  it('returns deterministic finite probabilities summing to one', () => {
    const first = recognizeGlyph(withBar());
    const second = recognizeGlyph(withBar());
    expect(first.classId).toBe(second.classId);
    expect(first.char).toBe(second.char);
    expect(first.confidence).toBeCloseTo(second.confidence, 8);
    expect(first.confidence).toBeGreaterThan(0);
    expect(first.confidence).toBeLessThanOrEqual(1);
    expect(CHAR_CLASSES).toContain(first.char);
    expect(first.probabilities).toHaveLength(36);
    const sum = Array.from(first.probabilities).reduce((total, value) => total + value, 0);
    expect(sum).toBeCloseTo(1, 5);
  });

  it('handles blank glyphs and glyph sequences', () => {
    const blankResult = recognizeGlyph(blank());
    expect(Number.isFinite(blankResult.confidence)).toBe(true);
    const glyphs: Glyph[] = [withBar(), blank(), withBar()].map((pixels, index) => ({
      box: { x: index * 10, y: 0, width: 10, height: 20 },
      pixels,
    }));
    const sequence = recognizeGlyphs(glyphs);
    expect(sequence.text).toHaveLength(3);
    expect(sequence.confidence).toBeGreaterThan(0);
    expect(sequence.minConfidence).toBeGreaterThan(0);
  });

  it('matches the Python quantised model on control glyphs', () => {
    let checked = 0;
    for (const fixture of CHAR_MINI_CNN_PARITY) {
      const binary = atob(fixture.pixels);
      const pixels = new Float32Array(32 * 32);
      for (let index = 0; index < pixels.length; index++) {
        pixels[index] = binary.charCodeAt(index) ? 1 : 0;
      }
      let expectedClass = 0;
      for (let classId = 1; classId < fixture.probabilities.length; classId++) {
        if (fixture.probabilities[classId] > fixture.probabilities[expectedClass]) {
          expectedClass = classId;
        }
      }
      const result = recognizeGlyph(pixels);
      expect(result.classId).toBe(expectedClass);
      expect(result.char).toBe(CHAR_CLASSES[expectedClass]);
      for (let classId = 0; classId < fixture.probabilities.length; classId++) {
        expect(Math.abs(result.probabilities[classId] - fixture.probabilities[classId])).toBeLessThan(0.002);
      }
      const sum = Array.from(result.probabilities).reduce((total, value) => total + value, 0);
      expect(sum).toBeCloseTo(1, 4);
      checked++;
    }
    expect(checked).toBeGreaterThanOrEqual(36);
  });

  it('exposes ranked top-k classes for a glyph', () => {
    const result = recognizeGlyph(withBar());
    const top = getTopClasses(result.probabilities, 3);
    expect(top).toHaveLength(3);
    expect(top[0].char).toBe(result.char);
    expect(top[0].confidence).toBeCloseTo(result.confidence, 8);
    expect(top[0].confidence).toBeGreaterThanOrEqual(top[1].confidence);
    expect(top[1].confidence).toBeGreaterThanOrEqual(top[2].confidence);
  });

  it('rejects wrong glyph dimensions', () => {
    expect(() => recognizeGlyph(new Float32Array(10))).toThrow(/Expected 1024/);
  });
});
