import { CHAR_CLASSES, MINI_CNN_META } from '../models/charMiniCnnModel';
import { recognizeGlyphs, type CharRecognition } from './charMiniCnn';
import { getHypotheses, normalizePlateText, type CountryHypothesis } from './plateFormats';
import type { Glyph } from './roiPreprocessor';

export interface DecodedAlternative {
  text: string;
  country?: string;
  score: number;
  confidence: number;
}

export interface DecodedPlate {
  text: string;
  country?: string;
  hypotheses: CountryHypothesis[];
  confidence: number;
  minConfidence: number;
  margin: number;
  rawText: string;
  rawConfidence: number;
  minCharConfidence: number;
  glyphCount: number;
  alternatives: DecodedAlternative[];
}

interface BeamState {
  chars: string[];
  probs: number[];
  secondProbs: number[];
  scoreSum: number;
}

const clampProbability = (value: number): number => Math.max(1e-9, Math.min(1, value));

const calibrateProbabilities = (probabilities: Float32Array): Float32Array => {
  const temperature = Number((MINI_CNN_META as { temperature?: number }).temperature ?? 1);
  if (!Number.isFinite(temperature) || Math.abs(temperature - 1) < 1e-6) {
    return probabilities;
  }
  const exponent = 1 / Math.max(0.25, temperature);
  const powered = new Float32Array(probabilities.length);
  let sum = 0;
  for (let index = 0; index < probabilities.length; index++) {
    const value = Math.pow(clampProbability(probabilities[index]), exponent);
    powered[index] = value;
    sum += value;
  }
  for (let index = 0; index < powered.length; index++) {
    powered[index] /= sum || 1;
  }
  return powered;
};

const VISUAL_CONFUSABLES: Record<string, string[]> = {
  '0': ['O'],
  O: ['0'],
  '1': ['I', '7'],
  I: ['1', '7'],
  '7': ['1', 'I'],
  '2': ['Z'],
  Z: ['2'],
  '5': ['S'],
  S: ['5'],
  '6': ['G'],
  G: ['6'],
  '8': ['B'],
  B: ['8'],
  T: ['7'],
  X: ['K'],
  K: ['X'],
};

const classOptions = (item: CharRecognition): Array<{ char: string; probability: number }> => {
  const calibrated = calibrateProbabilities(item.probabilities);
  const ranked = Array.from(calibrated)
    .map((probability, classId) => ({ char: CHAR_CLASSES[classId] ?? '', probability }))
    .sort((a, b) => b.probability - a.probability);
  const chosen = ranked
    .filter((option, index) => index === 0 || option.probability >= 0.045)
    .slice(0, 4)
    .filter((option) => option.char);
  if (!chosen.length) {
    return [{ char: item.char, probability: Math.max(0.01, item.confidence) }];
  }
  const byChar = new Map(ranked.map((option) => [option.char, option.probability]));
  const combined = new Map(chosen.map((option) => [option.char, option.probability]));
  for (const option of chosen.slice(0, 2)) {
    for (const confusable of VISUAL_CONFUSABLES[option.char] ?? []) {
      if (combined.has(confusable)) continue;
      const known = byChar.get(confusable);
      combined.set(confusable, Math.min(option.probability, Math.max(0.02, known ?? 0)));
    }
  }
  return Array.from(combined.entries())
    .map(([char, probability]) => ({ char, probability }))
    .sort((a, b) => b.probability - a.probability)
    .slice(0, 8);
};

const buildCandidate = (
  state: BeamState,
  deletedCount: number
): {
  text: string;
  confidence: number;
  minConfidence: number;
  margin: number;
  score: number;
} => {
  const text = normalizePlateText(state.chars.join(''));
  const count = Math.max(1, state.probs.length);
  const confidence = state.probs.reduce((sum, value) => sum + value, 0) / count;
  const minConfidence = state.probs.reduce((min, value) => Math.min(min, value), 1);
  const margin =
    state.probs.reduce((sum, value, index) => sum + Math.max(0, value - state.secondProbs[index]), 0) /
    count;
  const averageLogProbability =
    state.probs.reduce((sum, value) => sum + Math.log(clampProbability(value)), 0) / count;
  return {
    text,
    confidence,
    minConfidence,
    margin,
    score: averageLogProbability - deletedCount * 0.3,
  };
};

const withoutDeleted = (state: BeamState, deleted: number[]): BeamState => {
  const deleteSet = new Set(deleted);
  const chars: string[] = [];
  const probs: number[] = [];
  const secondProbs: number[] = [];
  for (let index = 0; index < state.chars.length; index++) {
    if (deleteSet.has(index)) continue;
    chars.push(state.chars[index]);
    probs.push(state.probs[index]);
    secondProbs.push(state.secondProbs[index]);
  }
  return { chars, probs, secondProbs, scoreSum: state.scoreSum };
};

/**
 * Pure format-constrained decoder over per-character distributions. It is
 * exported separately so tests can exercise format/ambiguity logic without
 * loading the CNN weights.
 */
export const decodeRecognitionSequence = (chars: CharRecognition[]): DecodedPlate => {
  if (!chars.length) {
    return {
      text: '',
      hypotheses: [],
      confidence: 0,
      minConfidence: 0,
      margin: 0,
      rawText: '',
      rawConfidence: 0,
      minCharConfidence: 0,
      glyphCount: 0,
      alternatives: [],
    };
  }

  const optionsPerGlyph = chars.map((item) => classOptions(item));
  const rawOption = chars.map((item) => {
    const calibrated = calibrateProbabilities(item.probabilities);
    let best = 0;
    for (let index = 1; index < calibrated.length; index++) {
      if (calibrated[index] > calibrated[best]) best = index;
    }
    const sorted = Array.from(calibrated).sort((a, b) => b - a);
    return {
      char: CHAR_CLASSES[best] ?? item.char,
      probability: calibrated[best],
      second: sorted[1] ?? 0,
    };
  });
  const rawText = normalizePlateText(rawOption.map((item) => item.char).join(''));
  const rawConfidence =
    rawOption.reduce((sum, item) => sum + item.probability, 0) / rawOption.length;
  const rawMin = rawOption.reduce((min, item) => Math.min(min, item.probability), 1);
  const rawMargin =
    rawOption.reduce((sum, item) => sum + Math.max(0, item.probability - item.second), 0) /
    rawOption.length;

  const beamWidth = 48;
  let beams: BeamState[] = [{ chars: [], probs: [], secondProbs: [], scoreSum: 0 }];
  for (let glyphIndex = 0; glyphIndex < chars.length; glyphIndex++) {
    const options = optionsPerGlyph[glyphIndex];
    const secondBest = options[1]?.probability ?? 0;
    const next: BeamState[] = [];
    for (const beam of beams) {
      for (const option of options) {
        next.push({
          chars: [...beam.chars, option.char],
          probs: [...beam.probs, option.probability],
          secondProbs: [...beam.secondProbs, secondBest],
          scoreSum: beam.scoreSum + Math.log(clampProbability(option.probability)),
        });
      }
    }
    next.sort((a, b) => b.scoreSum - a.scoreSum);
    beams = next.slice(0, beamWidth);
  }

  const candidateMap = new Map<string, { text: string; country?: string; score: number; confidence: number; minConfidence: number; margin: number }>();
  const evaluateState = (state: BeamState, deletedCount: number) => {
    if (state.chars.length < 4) return;
    const candidate = buildCandidate(state, deletedCount);
    if (!candidate.text) return;
    const hypotheses = getHypotheses(candidate.text);
    if (!hypotheses.length) return;
    const totalScore = candidate.score + (hypotheses[0]?.confidence ?? 0) * 0.02;
    const previous = candidateMap.get(candidate.text);
    if (previous && previous.score >= totalScore) return;
    candidateMap.set(candidate.text, {
      text: candidate.text,
      country: hypotheses[0]?.country,
      score: totalScore,
      confidence: candidate.confidence,
      minConfidence: candidate.minConfidence,
      margin: candidate.margin,
    });
  };

  for (const beam of beams) {
    evaluateState(beam, 0);
    for (let i = 0; i < beam.chars.length; i++) {
      evaluateState(withoutDeleted(beam, [i]), 1);
      for (let j = i + 1; j < beam.chars.length; j++) {
        evaluateState(withoutDeleted(beam, [i, j]), 2);
      }
    }
  }

  const ranked = Array.from(candidateMap.values()).sort((a, b) => b.score - a.score);
  if (!ranked.length) {
    return {
      text: rawText,
      hypotheses: [],
      country: undefined,
      confidence: rawConfidence,
      minConfidence: rawMin,
      margin: rawMargin,
      rawText,
      rawConfidence,
      minCharConfidence: rawMin,
      glyphCount: chars.length,
      alternatives: [],
    };
  }
  const best = ranked[0];
  const hypotheses = getHypotheses(best.text);
  const orderedHypotheses = best.country
    ? [
        ...hypotheses.filter((item) => item.country === best.country),
        ...hypotheses.filter((item) => item.country !== best.country),
      ]
    : hypotheses;
  return {
    text: best.text,
    country: orderedHypotheses[0]?.country,
    hypotheses: orderedHypotheses,
    confidence: best.confidence,
    minConfidence: best.minConfidence,
    margin: best.margin,
    rawText,
    rawConfidence,
    minCharConfidence: rawMin,
    glyphCount: chars.length,
    alternatives: ranked.slice(1, 6).map((item) => ({
      text: item.text,
      country: item.country,
      score: item.score,
      confidence: item.confidence,
    })),
  };
};

export const decodeGlyphSequence = (glyphs: Glyph[]): DecodedPlate => {
  const recognition = recognizeGlyphs(glyphs);
  return decodeRecognitionSequence(recognition.chars);
};
