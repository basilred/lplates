import { describe, it, expect } from 'vitest';
import { selectConsensus, type ConsensusFrame } from './ocrConsensus';

const frame = (overrides: Partial<ConsensusFrame> = {}): ConsensusFrame => ({
  text: 'A123BC77',
  confidence: 0.9,
  minConfidence: 0.8,
  margin: 0.5,
  country: 'ru',
  ...overrides,
});

describe('ocrConsensus precision-first guard', () => {
  it('requires two agreeing frames before becoming stable', () => {
    expect(selectConsensus([frame()])?.isStable).toBe(false);
    const outcome = selectConsensus([frame(), frame()]);
    expect(outcome?.isStable).toBe(true);
    expect(outcome?.bestText).toBe('A123BC77');
    expect(outcome?.country).toBe('ru');
    expect(outcome?.hypotheses[0]?.country).toBe('ru');
  });

  it('rejects low average confidence, low min confidence, and low margin', () => {
    expect(selectConsensus([frame({ confidence: 0.4 }), frame({ confidence: 0.4 })])?.isStable).toBe(false);
    expect(selectConsensus([frame({ minConfidence: 0.1 }), frame({ minConfidence: 0.1 })])?.isStable).toBe(false);
    expect(selectConsensus([frame({ margin: 0.01 }), frame({ margin: 0.01 })])?.isStable).toBe(false);
  });

  it('requires a consistent country hypothesis across frames', () => {
    expect(selectConsensus([frame()])?.isStable).toBe(false);
    expect(
      selectConsensus([frame({ country: undefined }), frame({ country: undefined })])?.isStable
    ).toBe(false);
    expect(selectConsensus([frame({ country: 'ru' }), frame({ country: 'ua' })])?.isStable).toBe(false);
  });

  it('never marks an unsupported format stable', () => {
    const retired = frame({ text: 'BAB123', country: undefined });
    const outcome = selectConsensus([retired, retired]);
    expect(outcome?.isStable).toBe(false);
    expect(outcome?.hypotheses).toEqual([]);
  });

  it('prefers a stable candidate even when a singleton differs', () => {
    const outcome = selectConsensus([
      frame(),
      frame(),
      frame({ text: 'A123BC78', confidence: 0.95, minConfidence: 0.9, margin: 0.6 }),
    ]);
    expect(outcome?.bestText).toBe('A123BC77');
    expect(outcome?.isStable).toBe(true);
  });
});
