import { getHypotheses, type CountryHypothesis } from './plateFormats';
import { OCR_GUARD_THRESHOLDS } from './ocrConfig';

export interface ConsensusFrame {
  text: string;
  confidence: number;
  minConfidence: number;
  margin: number;
  country?: string;
}

export interface GuardThresholds {
  consensusThreshold: number;
  minAvgConfidence: number;
  minCharConfidence: number;
  minMargin: number;
}

export interface ConsensusOutcome {
  bestText: string;
  isStable: boolean;
  confidence: number;
  country?: string;
  hypotheses: CountryHypothesis[];
  agreedCountry?: string;
}

interface CountEntry {
  count: number;
  sumConf: number;
  minConf: number;
  marginSum: number;
  countryCounts: Record<string, number>;
}

export const selectConsensus = (
  frames: ReadonlyArray<ConsensusFrame>,
  thresholds: GuardThresholds = OCR_GUARD_THRESHOLDS
): ConsensusOutcome | null => {
  if (!frames.length) return null;
  const counts: Record<string, CountEntry> = {};
  for (const candidate of frames) {
    const entry = counts[candidate.text] ?? {
      count: 0,
      sumConf: 0,
      minConf: 1,
      marginSum: 0,
      countryCounts: {},
    };
    entry.count++;
    entry.sumConf += candidate.confidence;
    entry.minConf = Math.min(entry.minConf, candidate.minConfidence);
    entry.marginSum += candidate.margin;
    if (candidate.country) {
      entry.countryCounts[candidate.country] = (entry.countryCounts[candidate.country] ?? 0) + 1;
    }
    counts[candidate.text] = entry;
  }
  const candidates = Object.keys(counts);
  candidates.sort((a, b) => counts[b].count - counts[a].count);
  const agreedCountryFor = (text: string): string | undefined => {
    const entries = Object.entries(counts[text]?.countryCounts ?? {});
    entries.sort((a, b) => b[1] - a[1]);
    return entries.length > 0 && entries[0][1] >= thresholds.consensusThreshold
      ? entries[0][0]
      : undefined;
  };
  const stableCandidate =
    candidates.find((text) => {
      const entry = counts[text];
      const avg = entry.sumConf / entry.count;
      return (
        entry.count >= thresholds.consensusThreshold &&
        avg >= thresholds.minAvgConfidence &&
        entry.minConf >= thresholds.minCharConfidence &&
        entry.marginSum / entry.count >= thresholds.minMargin &&
        getHypotheses(text).length > 0 &&
        agreedCountryFor(text) !== undefined
      );
    }) ?? null;
  const bestText = stableCandidate ?? candidates[0];
  const bestInfo = counts[bestText];
  const bestConfidence = bestInfo.sumConf / bestInfo.count;
  const agreedCountry = stableCandidate ? agreedCountryFor(bestText) : undefined;
  const rawHypotheses = getHypotheses(bestText);
  const hypotheses = agreedCountry
    ? [
        ...rawHypotheses.filter((item) => item.country === agreedCountry),
        ...rawHypotheses.filter((item) => item.country !== agreedCountry),
      ]
    : rawHypotheses;
  return {
    bestText,
    isStable: stableCandidate !== null,
    confidence: bestConfidence,
    country: hypotheses[0]?.country,
    hypotheses,
    agreedCountry,
  };
};
