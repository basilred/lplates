/// <reference types="vite/client" />
import { useState, useEffect, useCallback, useRef } from 'react';
import { prepareVideoFrame } from '../utils/roiPreprocessor';
import { recognizeGlyphs } from '../utils/charMiniCnn';
import { getHypotheses, normalizePlateText, type CountryHypothesis } from '../utils/plateFormats';

export interface OCRResult {
  text: string;
  confidence: number;
  isStable: boolean;
  country?: string;
  hypotheses?: CountryHypothesis[];
  plateImage?: ImageData;
}

export interface OCRTestResultDetail {
  text: string;
  confidence: number;
  isStable: boolean;
  timestamp: number;
  country?: string;
  hypotheses?: string[];
}

interface FrameCandidate {
  text: string;
  conf: number;
  minConf: number;
  country?: string;
}

const CONSENSUS_THRESHOLD = 2;
const MAX_BUFFER_SIZE = 30;
const MAX_MISSED_FRAMES = 15;
const MIN_AVG_CONFIDENCE = 0.45;
const MIN_CHAR_CONFIDENCE = 0.15;

const resolvePlateText = (
  rawText: string,
  chars: Array<{ char: string; confidence: number }>
): { text: string; confidence: number; minConfidence: number } => {
  const normalized = normalizePlateText(rawText);
  const statsFor = (indices: number[]) => {
    const kept = indices.map((index) => chars[index]).filter(Boolean);
    if (kept.length === 0) return { confidence: 0, minConfidence: 0 };
    return {
      confidence: kept.reduce((sum, item) => sum + item.confidence, 0) / kept.length,
      minConfidence: kept.reduce((min, item) => Math.min(min, item.confidence), 1),
    };
  };
  const allIndices = normalized.split('').map((_, index) => index);
  if (getHypotheses(normalized).length > 0) {
    return { text: normalized, ...statsFor(allIndices) };
  }

  const evaluateDeletions = (deletions: number[]) => {
    const deleteSet = new Set(deletions);
    const keptIndices = allIndices.filter((index) => !deleteSet.has(index));
    const candidate = keptIndices.map((index) => chars[index]?.char ?? '').join('');
    if (!candidate || getHypotheses(candidate).length === 0) return null;
    const stats = statsFor(keptIndices);
    return { text: candidate, ...stats, score: stats.minConfidence + stats.confidence };
  };

  for (let count = 1; count <= 2; count++) {
    let best: { text: string; confidence: number; minConfidence: number; score: number } | null = null;
    const indices = allIndices;
    const visit = (start: number, chosen: number[]) => {
      if (chosen.length === count) {
        const result = evaluateDeletions(chosen);
        if (result && (!best || result.score > best.score)) best = result;
        return;
      }
      for (let index = start; index < indices.length; index++) {
        visit(index + 1, [...chosen, indices[index]]);
      }
    };
    visit(0, []);
    if (best) return best;
  }
  return { text: normalized, ...statsFor(allIndices) };
};

export const useOCR = (
  isActive: boolean,
  videoRef: React.RefObject<HTMLVideoElement | null>,
  viewfinderRef?: React.RefObject<HTMLDivElement | null>
) => {
  const [isOCRReady, setIsOCRReady] = useState(false);
  const [lastResult, setLastResult] = useState<OCRResult | null>(null);
  const [previewResult, setPreviewResult] = useState<OCRResult | null>(null);
  const [initError] = useState<string | null>(null);

  const resultsBufferRef = useRef<FrameCandidate[]>([]);
  const missedFramesRef = useRef(0);
  const requestRef = useRef<number | null>(null);
  const lastProcessTimeRef = useRef<number>(0);
  const isPageVisibleRef = useRef(!document.hidden);
  const isActiveRef = useRef(isActive);

  useEffect(() => {
    isActiveRef.current = isActive;
  }, [isActive]);

  useEffect(() => {
    const handleVisibilityChange = () => {
      isPageVisibleRef.current = !document.hidden;
    };
    document.addEventListener('visibilitychange', handleVisibilityChange);
    return () => document.removeEventListener('visibilitychange', handleVisibilityChange);
  }, []);

  useEffect(() => {
    setIsOCRReady(isActive);
    if (!isActive) {
      resultsBufferRef.current = [];
      missedFramesRef.current = 0;
      setLastResult(null);
      setPreviewResult(null);
    }
  }, [isActive]);

  const emitTestResult = useCallback((detail: Omit<OCRTestResultDetail, 'timestamp'>) => {
    if (import.meta.env.DEV && typeof window !== 'undefined') {
      window.dispatchEvent(
        new CustomEvent<OCRTestResultDetail>('__test_ocr_result__', {
          detail: { ...detail, timestamp: performance.now() },
        })
      );
    }
  }, []);

  const processFrame = useCallback(async (time: number) => {
    if (!isActiveRef.current || !videoRef.current || !isOCRReady) {
      requestRef.current = requestAnimationFrame(processFrame);
      return;
    }
    if (!isPageVisibleRef.current) {
      requestRef.current = requestAnimationFrame(processFrame);
      return;
    }
    if (time - lastProcessTimeRef.current < 150) {
      requestRef.current = requestAnimationFrame(processFrame);
      return;
    }
    const video = videoRef.current;
    if (video.readyState < 2) {
      requestRef.current = requestAnimationFrame(processFrame);
      return;
    }

    try {
      lastProcessTimeRef.current = time;
      const frame = prepareVideoFrame(video, viewfinderRef?.current ?? null);
      if (frame && frame.glyphs.length >= 4) {
        const recognition = recognizeGlyphs(frame.glyphs);
        const resolved = resolvePlateText(recognition.text, recognition.chars);
        const cleanText = resolved.text;
        const confidence = resolved.confidence;
        const minConfidence = resolved.minConfidence;
        const hypotheses = getHypotheses(cleanText);
        const country = hypotheses[0]?.country;

        if (cleanText) {
          missedFramesRef.current = 0;
          setPreviewResult({
            text: cleanText,
            confidence,
            isStable: false,
            country,
            hypotheses,
            plateImage: frame.plateImage,
          });
          resultsBufferRef.current.push({
            text: cleanText,
            conf: confidence,
            minConf: minConfidence,
            country,
          });
          if (resultsBufferRef.current.length > MAX_BUFFER_SIZE) {
            resultsBufferRef.current.shift();
          }

          const counts: Record<
            string,
            {
              count: number;
              sumConf: number;
              minConf: number;
              countryCounts: Record<string, number>;
            }
          > = {};
          for (const candidate of resultsBufferRef.current) {
            const entry = counts[candidate.text] ?? {
              count: 0,
              sumConf: 0,
              minConf: 1,
              countryCounts: {},
            };
            entry.count++;
            entry.sumConf += candidate.conf;
            entry.minConf = Math.min(entry.minConf, candidate.minConf);
            if (candidate.country) {
              entry.countryCounts[candidate.country] =
                (entry.countryCounts[candidate.country] ?? 0) + 1;
            }
            counts[candidate.text] = entry;
          }

          const candidates = Object.keys(counts);
          candidates.sort((a, b) => counts[b].count - counts[a].count);
          const agreedCountryFor = (text: string): string | undefined => {
            const entries = Object.entries(counts[text]?.countryCounts ?? {});
            entries.sort((a, b) => b[1] - a[1]);
            return entries.length > 0 && entries[0][1] >= CONSENSUS_THRESHOLD
              ? entries[0][0]
              : undefined;
          };
          const stableCandidate =
            candidates.find((text) => {
              const entry = counts[text];
              const avg = entry.sumConf / entry.count;
              return (
                entry.count >= CONSENSUS_THRESHOLD &&
                avg >= MIN_AVG_CONFIDENCE &&
                entry.minConf >= MIN_CHAR_CONFIDENCE &&
                getHypotheses(text).length > 0 &&
                agreedCountryFor(text) !== undefined
              );
            }) ?? null;
          const bestText = stableCandidate ?? candidates[0];
          const bestInfo = counts[bestText];
          const bestConfidence = bestInfo.sumConf / bestInfo.count;
          const agreedCountry = stableCandidate ? agreedCountryFor(bestText) : undefined;
          const rawHypotheses = getHypotheses(bestText);
          const bestHypotheses = agreedCountry
            ? [
                ...rawHypotheses.filter((item) => item.country === agreedCountry),
                ...rawHypotheses.filter((item) => item.country !== agreedCountry),
              ]
            : rawHypotheses;
          const bestCountry = bestHypotheses[0]?.country;
          const isStableMatch = stableCandidate !== null;
          const countryList = bestHypotheses.map((item) => item.country);

          emitTestResult({
            text: bestText,
            confidence: bestConfidence,
            isStable: isStableMatch,
            country: bestCountry,
            hypotheses: countryList,
          });

          if (isStableMatch) {
            setLastResult({
              text: bestText,
              confidence: bestConfidence,
              isStable: true,
              country: bestCountry,
              hypotheses: bestHypotheses,
              plateImage: frame.plateImage,
            });
          } else {
            setPreviewResult({
              text: bestText,
              confidence: bestConfidence,
              isStable: false,
              country: bestCountry,
              hypotheses: bestHypotheses,
              plateImage: frame.plateImage,
            });
            setLastResult(null);
          }
        } else {
          emitTestResult({ text: '', confidence: 0, isStable: false });
          if (missedFramesRef.current > 3) setPreviewResult(null);
          setLastResult(null);
        }
      } else {
        emitTestResult({ text: '', confidence: 0, isStable: false });
        missedFramesRef.current++;
        if (missedFramesRef.current >= MAX_MISSED_FRAMES) {
          if (resultsBufferRef.current.length > 0) {
            resultsBufferRef.current = [];
            setPreviewResult(null);
            setLastResult(null);
          }
        } else if (resultsBufferRef.current.length > 0 && missedFramesRef.current % 2 === 0) {
          resultsBufferRef.current.shift();
        }
      }
    } catch (error) {
      if (isActiveRef.current) {
        console.error('OCR Process Error:', error);
      }
    }

    if (isActiveRef.current) {
      requestRef.current = requestAnimationFrame(processFrame);
    }
  }, [emitTestResult, isOCRReady, videoRef, viewfinderRef]);

  useEffect(() => {
    if (isActive && isOCRReady && !initError) {
      requestRef.current = requestAnimationFrame(processFrame);
    }
    return () => {
      if (requestRef.current) cancelAnimationFrame(requestRef.current);
    };
  }, [isActive, isOCRReady, initError, processFrame]);

  return {
    isReady: isOCRReady && !initError,
    lastResult,
    previewResult,
    isModelLoading: !isOCRReady && !initError,
    error: initError,
  };
};
