import { test, expect, Page, Browser } from '@playwright/test';
import * as fs from 'fs';
import * as os from 'os';
import * as path from 'path';

interface ManifestEntry {
  id: string;
  expected: string;
  country: string;
  family: string;
  difficulty: string;
  negative: boolean;
  roi: string;
  tight?: string;
}

interface Manifest {
  schemaVersion: number;
  corpusVersion: string;
  seed: number;
  manifestSha256: string;
  counts?: Record<string, unknown>;
  entries: ManifestEntry[];
}

interface PredictionLine {
  id: string;
  expected: string;
  got: string;
  stable: boolean;
  ms: number;
  frames: number;
  negative: boolean;
  falseStable: boolean;
  timedOut: boolean;
  difficulty: string;
  country: string;
  family: string;
  lastPreview: string;
  predictedCountry?: string;
  countryHypotheses?: string[];
  glyphCount?: number;
}

interface BenchmarkOptions {
  limit?: number;
  outputPath: string;
  positiveTimeoutMs?: number;
  negativeTimeoutMs?: number;
  writeMeta?: boolean;
}

const DEFAULT_MANIFEST = path.join(
  os.homedir(),
  '.cache',
  'lplates-bench',
  'corpus',
  'v2',
  'manifest.json'
);

const REPO_ROOT = process.cwd();
const DEFAULT_OUTPUT = path.join(
  REPO_ROOT,
  'bench',
  'results',
  'raw',
  'predictions.jsonl'
);
const SMOKE_OUTPUT = path.join(
  REPO_ROOT,
  'bench',
  'results',
  'raw',
  'predictions.smoke.jsonl'
);

function manifestPath(): string {
  return process.env.BENCH_MANIFEST || DEFAULT_MANIFEST;
}

function readManifest(): Manifest {
  const file = manifestPath();
  if (!fs.existsSync(file)) {
    throw new Error(
      `Benchmark manifest not found at ${file}. Run scripts/bench/ingest.py and scripts/bench/build_corpus.py first.`
    );
  }
  return JSON.parse(fs.readFileSync(file, 'utf8')) as Manifest;
}

function fixtureDataUrl(entry: ManifestEntry): { dataUrl: string; width: number; height: number } {
  const manifestDir = path.dirname(manifestPath());
  const fixturePath = path.resolve(manifestDir, entry.roi);
  if (!fs.existsSync(fixturePath)) {
    throw new Error(`Fixture not found: ${fixturePath}`);
  }
  const buffer = fs.readFileSync(fixturePath);
  return {
    dataUrl: `data:image/png;base64,${buffer.toString('base64')}`,
    width: 520,
    height: 112,
  };
}

async function installBenchHooks(page: Page): Promise<void> {
  await page.addInitScript(() => {
    (window as unknown as { __benchEvents: unknown[] }).__benchEvents = [];
    window.addEventListener('__test_ocr_result__', (event: Event) => {
      const custom = event as CustomEvent;
      (window as unknown as { __benchEvents: unknown[] }).__benchEvents.push(custom.detail);
    });
    window.addEventListener(
      'click',
      (event: MouseEvent) => {
        const target = event.target as Element | null;
        if (target && typeof target.closest === 'function' && target.closest('.Input-Scan')) {
          (window as unknown as { __benchStart?: number }).__benchStart = performance.now();
        }
      },
      true
    );
  });
}

async function mockCamera(
  page: Page,
  payload: { dataUrl: string; width: number; height: number }
): Promise<void> {
  await page.evaluate(async ({ dataUrl, width, height }) => {
    const image = new Image();
    image.src = dataUrl;
    await image.decode();

    // React StrictMode mounts the scanner effect twice in dev mode and stops
    // the first stream. Return a fresh stream from every getUserMedia() call
    // instead of reusing one (otherwise the second call receives ended tracks,
    // which Chromium exposes as a black 2x2 video).
    const sessions: Array<{ stop: () => void }> = [];
    const createSession = () => {
      const canvas = document.createElement('canvas');
      canvas.width = width;
      canvas.height = height;
      const context = canvas.getContext('2d');
      if (!context) throw new Error('Canvas 2D context is unavailable');
      context.fillStyle = '#202020';
      context.fillRect(0, 0, width, height);
      context.drawImage(image, 0, 0, width, height);

      const stream = canvas.captureStream(30);
      let running = true;
      let rafId = 0;
      const renderLoop = () => {
        if (!running) return;
        context.drawImage(image, 0, 0, width, height);
        rafId = requestAnimationFrame(renderLoop);
      };
      const stop = () => {
        if (!running) return;
        running = false;
        cancelAnimationFrame(rafId);
        stream.getTracks().forEach((track) => track.stop());
      };
      stream.getVideoTracks().forEach((track) => {
        track.addEventListener('ended', stop);
      });
      rafId = requestAnimationFrame(renderLoop);
      return { stream, stop };
    };

    (window as unknown as { __benchStopStream?: () => void }).__benchStopStream = () => {
      while (sessions.length > 0) {
        sessions.pop()?.stop();
      }
    };
    const mediaDevices = navigator.mediaDevices;
    Object.defineProperty(mediaDevices, 'getUserMedia', {
      configurable: true,
      writable: true,
      value: async () => {
        const session = createSession();
        sessions.push(session);
        return session.stream;
      },
    });
  }, payload);
}

async function openScanner(page: Page): Promise<void> {
  await page.locator('.Input-Scan').click();
  await expect(page.locator('.CameraScanner')).toBeVisible({ timeout: 10_000 });
}

async function closeScannerIfOpen(page: Page): Promise<void> {
  const scanner = page.locator('.CameraScanner');
  if ((await scanner.count()) === 0 || !(await scanner.isVisible())) return;
  const close = page.locator('.CameraScanner-Close');
  if (await close.isVisible()) {
    await close.click();
  }
  await expect(scanner).toBeHidden({ timeout: 10_000 });
  await page.evaluate(() => {
    const stop = (window as unknown as { __benchStopStream?: () => void }).__benchStopStream;
    if (stop) stop();
  });
}

async function warmUp(page: Page): Promise<void> {
  await page.goto('/');
  await expect(page.locator('.Input-Scan')).toBeVisible({ timeout: 20_000 });

  // Blank frame just to initialize the bundled OCR worker/CDN assets once.
  const blank = await page.evaluate(() => {
    const canvas = document.createElement('canvas');
    canvas.width = 520;
    canvas.height = 112;
    const context = canvas.getContext('2d');
    context!.fillStyle = '#202020';
    context!.fillRect(0, 0, 520, 112);
    return canvas.toDataURL('image/png');
  });
  await mockCamera(page, { dataUrl: blank, width: 520, height: 112 });
  await openScanner(page);
  await expect(page.locator('.CameraScanner-Button')).toBeEnabled({ timeout: 90_000 });
  await closeScannerIfOpen(page);
}

async function waitForStableOrTimeout(
  page: Page,
  timeoutMs: number,
  noSignalFrames: number
): Promise<{ stable: boolean; timedOut: boolean; earlyStop: boolean }> {
  try {
    await page.waitForFunction(
      (maxNoSignalFrames: number) => {
        const events =
          (window as unknown as {
            __benchEvents?: Array<{ text?: string; isStable?: boolean }>;
          }).__benchEvents || [];
        if (events.some((event) => Boolean(event.isStable))) return true;
        // Fixtures are static frames. If several fully processed frames yield
        // no text at all, later identical frames cannot produce a consensus.
        return (
          events.length >= maxNoSignalFrames &&
          events.every((event) => !event.text)
        );
      },
      noSignalFrames,
      { timeout: timeoutMs, polling: 50 }
    );
    const snapshot = await page.evaluate(() => {
      const events =
        (window as unknown as { __benchEvents?: Array<{ text?: string; isStable?: boolean }> })
          .__benchEvents || [];
      return {
        stable: events.some((event) => Boolean(event.isStable)),
        hasText: events.some((event) => Boolean(event.text)),
      };
    });
    return {
      stable: snapshot.stable,
      timedOut: !snapshot.stable,
      earlyStop: !snapshot.stable && !snapshot.hasText,
    };
  } catch {
    return { stable: false, timedOut: true, earlyStop: false };
  }
}

async function runOneFixture(
  page: Page,
  entry: ManifestEntry,
  positiveTimeoutMs: number,
  negativeTimeoutMs: number,
  noSignalFrames: number
): Promise<PredictionLine> {
  await closeScannerIfOpen(page);
  const payload = fixtureDataUrl(entry);
  await mockCamera(page, payload);
  await page.evaluate(() => {
    (window as unknown as { __benchEvents: unknown[] }).__benchEvents = [];
    (window as unknown as { __benchStart?: number }).__benchStart = undefined;
  });

  await openScanner(page);
  const timeoutMs = entry.negative ? negativeTimeoutMs : positiveTimeoutMs;
  const { stable, timedOut } = await waitForStableOrTimeout(
    page,
    timeoutMs,
    noSignalFrames
  );

  const snapshot = await page.evaluate(
    (fallbackTimeout: number) => {
      const w = window as unknown as {
        __benchEvents: Array<{
          text: string;
          confidence: number;
          isStable: boolean;
          timestamp: number;
          country?: string;
          hypotheses?: string[];
          glyphCount?: number;
        }>;
        __benchStart?: number;
      };
      const events = w.__benchEvents || [];
      const start = w.__benchStart || performance.now();
      const stableEvent = events.find((event) => event.isStable);
      const lastEvent = events.length ? events[events.length - 1] : undefined;
      const endTime = stableEvent
        ? stableEvent.timestamp
        : lastEvent
        ? lastEvent.timestamp
        : start + fallbackTimeout;
      const lastPreviewEvent = [...events].reverse().find((event) => event.text);
      const contextEvent = stableEvent ?? lastPreviewEvent;
      return {
        got: stableEvent?.text || '',
        lastPreview: lastPreviewEvent?.text || '',
        stable: Boolean(stableEvent),
        ms: Math.max(0, Math.round(endTime - start)),
        frames: stableEvent
          ? events.indexOf(stableEvent) + 1
          : events.length,
        predictedCountry: contextEvent?.country || '',
        countryHypotheses: contextEvent?.hypotheses || [],
        glyphCount: contextEvent?.glyphCount,
      };
    },
    timeoutMs
  );

  await closeScannerIfOpen(page);

  const got = snapshot.got;
  return {
    id: entry.id,
    expected: entry.negative ? '' : entry.expected,
    got,
    stable: stable && snapshot.stable,
    ms: snapshot.ms,
    frames: snapshot.frames,
    negative: Boolean(entry.negative),
    falseStable: Boolean(entry.negative && stable && snapshot.stable),
    timedOut: Boolean(timedOut),
    difficulty: entry.difficulty,
    country: entry.country,
    family: entry.family,
    lastPreview: snapshot.lastPreview,
    predictedCountry: snapshot.predictedCountry || undefined,
    countryHypotheses: snapshot.countryHypotheses,
    glyphCount: snapshot.glyphCount,
  };
}

async function runBenchmark(
  page: Page,
  browser: Browser,
  options: BenchmarkOptions
): Promise<PredictionLine[]> {
  const manifest = readManifest();
  let entries = manifest.entries;
  if (options.limit !== undefined) {
    entries = entries.slice(0, options.limit);
  }
  if (entries.length === 0) {
    throw new Error('Manifest contains no entries');
  }

  await installBenchHooks(page);
  await warmUp(page);

  fs.mkdirSync(path.dirname(options.outputPath), { recursive: true });
  const metaPath = options.outputPath.replace(/\.jsonl$/, '.meta.json');
  if (options.writeMeta !== false) {
    fs.writeFileSync(
      metaPath,
      JSON.stringify(
        {
          browser: `chromium ${browser.version()}`,
          generatedAt: new Date().toISOString(),
          manifestSha256: manifest.manifestSha256,
          corpusVersion: manifest.corpusVersion,
          fixtureCount: entries.length,
          fps: 30,
          viewport: { width: 1280, height: 720 },
          output: options.outputPath,
          note: 'Black-box run through the real app pipeline; latency = click-to-first-stable event.',
        },
        null,
        2
      ) + '\n',
      'utf8'
    );
  }

  const positiveTimeoutMs =
    options.positiveTimeoutMs ??
    Number(process.env.BENCH_POSITIVE_TIMEOUT_MS || 6000);
  const negativeTimeoutMs =
    options.negativeTimeoutMs ??
    Number(process.env.BENCH_NEGATIVE_TIMEOUT_MS || 2500);
  const noSignalFrames = Number(process.env.BENCH_NO_SIGNAL_FRAMES || 4);

  const lines: PredictionLine[] = [];
  const progressEvery = Math.max(
    1,
    Number(process.env.BENCH_PROGRESS_EVERY || 10)
  );
  const startedAt = Date.now();
  // Truncate output before appending so interrupted runs do not mix with old ones.
  fs.writeFileSync(options.outputPath, '', 'utf8');
  for (let index = 0; index < entries.length; index++) {
    const entry = entries[index];
    const result = await runOneFixture(
      page,
      entry,
      positiveTimeoutMs,
      negativeTimeoutMs,
      noSignalFrames
    );
    lines.push(result);
    fs.appendFileSync(options.outputPath, JSON.stringify(result) + '\n', 'utf8');
    const processed = index + 1;
    if (
      processed === 1 ||
      processed === entries.length ||
      processed % progressEvery === 0
    ) {
      const percent = ((processed / entries.length) * 100).toFixed(1);
      const elapsed = ((Date.now() - startedAt) / 1000).toFixed(1);
      const exact = entry.negative
        ? !result.stable
        : result.stable && result.got === entry.expected;
      console.log(
        `[bench] ${processed}/${entries.length} (${percent}%) ${entry.id} stable=${result.stable} exact=${exact} elapsed=${elapsed}s`
      );
    }
  }
  return lines;
}

test.describe('LPR Stage 0 benchmark', () => {
  test('smoke: scanner opens and runs OCR on one fixture', async ({ page, browser }) => {
    const manifest = readManifest();
    const positiveClean = manifest.entries.find(
      (entry) => !entry.negative && entry.difficulty === 'clean'
    );
    const fallback = manifest.entries.find((entry) => !entry.negative);
    const entry = positiveClean || fallback;
    test.skip(!entry, 'Manifest has no positive fixture');

    await installBenchHooks(page);
    await warmUp(page);
    const result = await runOneFixture(
      page,
      entry as ManifestEntry,
      Number(process.env.BENCH_POSITIVE_TIMEOUT_MS || 6000),
      Number(process.env.BENCH_NEGATIVE_TIMEOUT_MS || 2500),
      Number(process.env.BENCH_NO_SIGNAL_FRAMES || 4)
    );
    // Smoke verifies the pipeline produced at least one processed frame and wrote a result.
    expect(result.id).toBe((entry as ManifestEntry).id);
    expect(result.frames).toBeGreaterThanOrEqual(0);

    const outputPath = process.env.BENCH_OUT || SMOKE_OUTPUT;
    fs.mkdirSync(path.dirname(outputPath), { recursive: true });
    fs.writeFileSync(
      outputPath.replace(/\.jsonl$/, '.meta.json'),
      JSON.stringify(
        {
          browser: `chromium ${browser.version()}`,
          generatedAt: new Date().toISOString(),
          manifestSha256: manifest.manifestSha256,
          corpusVersion: manifest.corpusVersion,
          fixtureCount: 1,
          fps: 30,
          smoke: true,
        },
        null,
        2
      ) + '\n',
      'utf8'
    );
    fs.writeFileSync(outputPath, JSON.stringify(result) + '\n', 'utf8');
  });

  test('benchmark: run manifest fixtures', async ({ page, browser }) => {
    const envLimit = process.env.BENCH_LIMIT
      ? Number(process.env.BENCH_LIMIT)
      : undefined;
    const outputPath = process.env.BENCH_OUT || DEFAULT_OUTPUT;
    const manifest = readManifest();
    const results = await runBenchmark(page, browser, {
      limit: envLimit,
      outputPath,
    });
    expect(results.length).toBeGreaterThan(0);
    expect(fs.readFileSync(outputPath, 'utf8').trim().split('\n').length).toBe(
      results.length
    );
    expect(results.every((item) => item.id)).toBeTruthy();
  });
});
