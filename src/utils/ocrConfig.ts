import type { GuardThresholds } from './ocrConsensus';

/**
 * Precision-first stable guard thresholds calibrated on the validation split
 * by scripts/ocr/calibrate_guard.py (never on the eval corpus).
 */
export const OCR_GUARD_THRESHOLDS: GuardThresholds = {
  consensusThreshold: 2,
  minAvgConfidence: 0.5,
  minCharConfidence: 0.3,
  minMargin: 0.1,
};
