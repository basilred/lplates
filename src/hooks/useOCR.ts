/// <reference types="vite/client" />
import { useState, useEffect, useCallback, useRef } from 'react';
import { prepareVideoFrame } from '../utils/roiPreprocessor';
import { decodeGlyphSequence } from '../utils/plateDecoder';
import { OCR_GUARD_THRESHOLDS } from '../utils/ocrConfig';
import { selectConsensus, type ConsensusFrame } from '../utils/ocrConsensus';
import type { CountryHypothesis } from '../utils/plateFormats';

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
  glyphCount?: number;
}

const MAX_BUFFER_SIZE = 30;
const MAX_MISSED_FRAMES = 15;

export const useOCR = (
  isActive: boolean,
  videoRef: React.RefObject<HTMLVideoElement | null>,
  viewfinderRef?: React.RefObject<HTMLDivElement | null>
) => {
  const [isOCRReady, setIsOCRReady] = useState(false);
  const [lastResult, setLastResult] = useState<OCRResult | null>(null);
  const [previewResult, setPreviewResult] = useState<OCRResult | null>(null);
  const [initError] = useState<string | null>(null);
  const resultsBufferRef = useRef<ConsensusFrame[]>([]);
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
      const glyphCount = frame?.glyphs.length ?? 0;
      if (frame && glyphCount >= 4) {
        const decoded = decodeGlyphSequence(frame.glyphs);
        const cleanText = decoded.text;
        const hypotheses = decoded.hypotheses;
        const country = decoded.country ?? hypotheses[0]?.country;
        const confidence = decoded.confidence;
        const minConfidence = decoded.minConfidence;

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
            confidence,
            minConfidence,
            margin: decoded.margin,
            country,
          });
          if (resultsBufferRef.current.length > MAX_BUFFER_SIZE) resultsBufferRef.current.shift();

          const outcome = selectConsensus(resultsBufferRef.current, OCR_GUARD_THRESHOLDS)!;
          const {
            bestText,
            isStable: isStableMatch,
            confidence: bestConfidence,
            country: bestCountry,
            hypotheses: bestHypotheses,
          } = outcome;

          emitTestResult({
            text: bestText,
            confidence: bestConfidence,
            isStable: isStableMatch,
            country: bestCountry,
            hypotheses: bestHypotheses.map((item) => item.country),
            glyphCount,
          });

          if (isStableMatch) {
            setLastResult({
              text: bestText, confidence: bestConfidence, isStable: true,
              country: bestCountry, hypotheses: bestHypotheses, plateImage: frame.plateImage,
            });
          } else {
            setPreviewResult({
              text: bestText, confidence: bestConfidence, isStable: false,
              country: bestCountry, hypotheses: bestHypotheses, plateImage: frame.plateImage,
            });
            setLastResult(null);
          }
        } else {
          emitTestResult({ text: '', confidence: 0, isStable: false, glyphCount });
          setLastResult(null);
        }
      } else {
        emitTestResult({ text: '', confidence: 0, isStable: false, glyphCount });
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
      if (isActiveRef.current) console.error('OCR Process Error:', error);
    }

    if (isActiveRef.current) requestRef.current = requestAnimationFrame(processFrame);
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
