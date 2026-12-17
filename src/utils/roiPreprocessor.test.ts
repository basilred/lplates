import { describe, it, expect, vi, afterEach } from 'vitest';
import {
  ROI_HEIGHT,
  ROI_WIDTH,
  computeSourceRoiRect,
  extractRoiPixels,
  toGrayscale,
  normalizeContrast,
  trimUniformBorders,
  resizeGray,
  otsuThreshold,
  binarizeOtsu,
  preprocessRoiPixels,
  findPlateBounds,
  cropGray,
  adaptiveInkMask,
  segmentCharacters,
  type RgbaImage,
  type GrayImage,
} from './roiPreprocessor';

const makeRgba = (
  width: number,
  height: number,
  paint: (x: number, y: number) => [number, number, number, number]
): RgbaImage => {
  const data = new Uint8ClampedArray(width * height * 4);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      const [r, g, b, a] = paint(x, y);
      const offset = (y * width + x) * 4;
      data[offset] = r;
      data[offset + 1] = g;
      data[offset + 2] = b;
      data[offset + 3] = a;
    }
  }
  return { data, width, height };
};

const makeGray = (
  width: number,
  height: number,
  paint: (x: number, y: number) => number
): GrayImage => {
  const data = new Uint8Array(width * height);
  for (let y = 0; y < height; y++) {
    for (let x = 0; x < width; x++) {
      data[y * width + x] = paint(x, y);
    }
  }
  return { data, width, height };
};

const makePlateImage = (): RgbaImage =>
  makeRgba(240, 60, (x, y) => {
    const inPlate = x >= 24 && x < 216 && y >= 8 && y < 52;
    if (!inPlate) return [90, 95, 100, 255];
    const inBorder =
      x < 28 || x >= 212 || y < 12 || y >= 48;
    const charBand =
      y >= 20 && y <= 40 && x >= 42 && x < 198 && Math.floor((x - 42) / 18) % 2 === 0;
    if (inBorder || charBand) return [10, 10, 10, 255];
    return [235, 235, 230, 255];
  });

describe('roiPreprocessor geometry', () => {
  it('uses the whole frame when the source already has ROI aspect', () => {
    const rect = computeSourceRoiRect(
      520,
      112,
      { x: 0, y: 0, width: 1280, height: 720 },
      { x: 470, y: 323, width: 340, height: 73 }
    );
    expect(rect).toEqual({ x: 0, y: 0, width: 520, height: 112 });
  });

  it('maps the centered viewfinder for a landscape 16:9 feed', () => {
    const rect = computeSourceRoiRect(
      1280,
      720,
      { x: 0, y: 0, width: 1280, height: 720 },
      { x: 470, y: 323.3846, width: 340, height: 73.2308 }
    );
    expect(rect.x).toBeCloseTo(470, 2);
    expect(rect.y).toBeCloseTo(323.3846, 2);
    expect(rect.width).toBeCloseTo(340, 2);
    expect(rect.height).toBeCloseTo(73.2308, 2);
  });

  it('maps a viewfinder on a portrait object-fit: cover layout', () => {
    const videoRect = { x: 0, y: 0, width: 390, height: 844 };
    const viewfinder = { x: 29.25, y: 386.3, width: 331.5, height: 71.4 };
    const rect = computeSourceRoiRect(1280, 720, videoRect, viewfinder);

    const scale = Math.max(390 / 1280, 844 / 720);
    const offsetX = (390 - 1280 * scale) / 2;
    const offsetY = (844 - 720 * scale) / 2;
    expect(rect.x).toBeCloseTo((viewfinder.x - offsetX) / scale, 4);
    expect(rect.y).toBeCloseTo((viewfinder.y - offsetY) / scale, 4);
    expect(rect.width).toBeCloseTo(viewfinder.width / scale, 4);
    expect(rect.height).toBeCloseTo(viewfinder.height / scale, 4);
    expect(rect.x + rect.width / 2).toBeCloseTo(640, 1);
  });

  it('falls back to the central ROI crop when the viewfinder is hidden', () => {
    const rect = computeSourceRoiRect(
      1280,
      720,
      { x: 0, y: 0, width: 1280, height: 720 },
      null
    );
    expect(rect.width).toBe(1280);
    expect(rect.height).toBeCloseTo(1280 / (520 / 112), 4);
    expect(rect.x).toBe(0);
    expect(rect.y).toBeCloseTo((720 - rect.height) / 2, 4);
  });

  it('clamps an off-screen viewfinder into the source frame', () => {
    const rect = computeSourceRoiRect(
      1280,
      720,
      { x: 0, y: 0, width: 1280, height: 720 },
      { x: -500, y: 100, width: 100, height: 21.5 }
    );
    expect(rect.x).toBe(0);
    expect(rect.width).toBe(1);
    expect(rect.height).toBeGreaterThan(0);
  });
});

describe('roiPreprocessor canvas extraction', () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it('extracts and scales a 520x112 ROI with source pixels', () => {
    const sourceWidth = 1040;
    const sourceHeight = 224;
    const sourcePixels = makeRgba(sourceWidth, sourceHeight, (x) =>
      x < sourceWidth / 2 ? [255, 0, 0, 255] : [0, 0, 255, 255]
    );

    class FakeCanvas {
      width = 0;
      height = 0;
      private buffer = new Uint8ClampedArray(0);

      getContext() {
        return {
          imageSmoothingEnabled: true,
          imageSmoothingQuality: 'high',
          drawImage: (
            source: unknown,
            sx: number,
            sy: number,
            sw: number,
            sh: number,
            _dx: number,
            _dy: number,
            dw: number,
            dh: number
          ) => {
            const pixels = (source as { __pixels: RgbaImage }).__pixels;
            this.buffer = new Uint8ClampedArray(dw * dh * 4);
            for (let y = 0; y < dh; y++) {
              const srcY = Math.min(
                pixels.height - 1,
                Math.max(0, Math.floor(sy + ((y + 0.5) * sh) / dh))
              );
              for (let x = 0; x < dw; x++) {
                const srcX = Math.min(
                  pixels.width - 1,
                  Math.max(0, Math.floor(sx + ((x + 0.5) * sw) / dw))
                );
                const srcOffset = (srcY * pixels.width + srcX) * 4;
                const dstOffset = (y * dw + x) * 4;
                this.buffer[dstOffset] = pixels.data[srcOffset];
                this.buffer[dstOffset + 1] = pixels.data[srcOffset + 1];
                this.buffer[dstOffset + 2] = pixels.data[srcOffset + 2];
                this.buffer[dstOffset + 3] = pixels.data[srcOffset + 3];
              }
            }
          },
          getImageData: (_x: number, _y: number, width: number, height: number) => ({
            data: new Uint8ClampedArray(this.buffer),
            width,
            height,
          }),
        };
      }
    }

    vi.stubGlobal('document', {
      createElement: (tag: string) => {
        if (tag === 'canvas') return new FakeCanvas();
        throw new Error(`Unexpected element: ${tag}`);
      },
    });

    const video = {
      videoWidth: sourceWidth,
      videoHeight: sourceHeight,
      readyState: 4,
      __pixels: sourcePixels,
      getBoundingClientRect: () => ({
        left: 0,
        top: 0,
        width: sourceWidth,
        height: sourceHeight,
        right: sourceWidth,
        bottom: sourceHeight,
      }),
    } as unknown as HTMLVideoElement;

    const result = extractRoiPixels(video, null);
    expect(result).not.toBeNull();
    expect(result?.width).toBe(ROI_WIDTH);
    expect(result?.height).toBe(ROI_HEIGHT);
    expect(result?.data[0]).toBe(255);
    expect(result?.data[1]).toBe(0);
    const lastPixel = ((ROI_HEIGHT - 1) * ROI_WIDTH + (ROI_WIDTH - 1)) * 4;
    expect(result?.data[lastPixel]).toBe(0);
    expect(result?.data[lastPixel + 2]).toBe(255);
  });
});

describe('roiPreprocessor image pipeline', () => {
  it('converts RGBA to Rec.709 grayscale', () => {
    const image = makeRgba(3, 1, (x) => {
      if (x === 0) return [255, 0, 0, 255];
      if (x === 1) return [0, 255, 0, 255];
      return [0, 0, 255, 255];
    });
    const gray = toGrayscale(image);
    expect(Array.from(gray.data)).toEqual([54, 182, 18]);
  });

  it('normalizes low-contrast grayscale to the full range', () => {
    const gray = makeGray(16, 4, (x) => (x % 2 === 0 ? 100 : 110));
    const normalized = normalizeContrast(gray);
    expect(Math.min(...normalized.data)).toBe(0);
    expect(Math.max(...normalized.data)).toBe(255);
  });

  it('trims uniform borders but keeps the content and protects degenerate images', () => {
    const gray = makeGray(100, 40, (x, y) => {
      const inside = x >= 20 && x < 80 && y >= 10 && y < 30;
      return inside ? ((x + y) % 2 === 0 ? 0 : 255) : 128;
    });
    const trimmed = trimUniformBorders(gray);
    expect(trimmed.trimmed).toBe(true);
    expect(trimmed.bounds).toEqual({ left: 18, top: 8, right: 82, bottom: 32 });
    expect(trimmed.image.width).toBe(64);
    expect(trimmed.image.height).toBe(24);

    const uniform = makeGray(40, 20, () => 128);
    const fallback = trimUniformBorders(uniform);
    expect(fallback.trimmed).toBe(false);
    expect(fallback.bounds).toEqual({ left: 0, top: 0, right: 40, bottom: 20 });
  });

  it('resizes grayscale to canonical ROI dimensions', () => {
    const gray = makeGray(10, 5, () => 200);
    const resized = resizeGray(gray, ROI_WIDTH, ROI_HEIGHT);
    expect(resized.width).toBe(ROI_WIDTH);
    expect(resized.height).toBe(ROI_HEIGHT);
    expect(resized.data[0]).toBe(200);
  });

  it('binarizes with the majority class as white background for both polarities', () => {
    const lightBackground = makeGray(10, 10, (x, y) =>
      x >= 1 && x <= 2 && y >= 1 && y <= 8 ? 20 : 230
    );
    const threshold = otsuThreshold(lightBackground);
    const normal = binarizeOtsu(lightBackground, threshold);
    expect(normal.inkRatio).toBeCloseTo(0.16, 2);
    expect(normal.image.data[0]).toBe(255);
    expect(normal.image.data[11]).toBe(0);

    const darkBackground = makeGray(10, 10, (x, y) =>
      x >= 1 && x <= 2 && y >= 1 && y <= 8 ? 230 : 20
    );
    const inverted = binarizeOtsu(darkBackground, otsuThreshold(darkBackground));
    expect(inverted.image.data[0]).toBe(255);
    expect(inverted.image.data[11]).toBe(0);
  });

  it('preprocesses a synthetic plate into canonical binary ImageData', () => {
    const result = preprocessRoiPixels(makePlateImage());
    expect(result).not.toBeNull();
    expect(result?.plateImage.width).toBe(ROI_WIDTH);
    expect(result?.plateImage.height).toBe(ROI_HEIGHT);
    expect(result?.metrics.trimmed).toBe(true);
    expect(result?.metrics.inkRatio).toBeGreaterThan(0.05);
    expect(result?.metrics.inkRatio).toBeLessThan(0.7);
    const { data } = result!.plateImage;
    for (let index = 0; index < data.length; index += 4) {
      expect(data[index]).toBe(data[index + 1]);
      expect(data[index]).toBe(data[index + 2]);
      expect(data[index] === 0 || data[index] === 255).toBe(true);
      expect(data[index + 3]).toBe(255);
    }
  });

  it('rejects uniform and low-contrast frames through the text gate', () => {
    expect(preprocessRoiPixels(makeRgba(100, 30, () => [128, 128, 128, 255]))).toBeNull();
    const weakNoise = makeRgba(100, 30, (x, y) => {
      const value = (x + y) % 2 === 0 ? 126 : 130;
      return [value, value, value, 255];
    });
    expect(preprocessRoiPixels(weakNoise)).toBeNull();
  });
});

describe('roiPreprocessor stage 2 plate isolation and segmentation', () => {
  it('isolates a light plate on a dark background and joins split halves', () => {
    const gray = makeGray(520, 112, (x, y) => {
      const inPlate = x >= 50 && x < 470 && y >= 15 && y < 97;
      if (!inPlate) return 25;
      if (x >= 258 && x < 262) return 20;
      const isChar = y >= 36 && y < 76 && x % 24 >= 6 && x % 24 < 14;
      return isChar ? 30 : 235;
    });
    const bounds = findPlateBounds(gray);
    expect(bounds).not.toBeNull();
    expect(bounds!.left).toBeLessThanOrEqual(54);
    expect(bounds!.right).toBeGreaterThanOrEqual(466);
    expect(bounds!.top).toBeLessThanOrEqual(20);
    expect(bounds!.bottom).toBeGreaterThanOrEqual(92);
    const cropped = cropGray(gray, bounds!);
    expect(cropped.width).toBeGreaterThan(400);
  });

  it('builds an adaptive ink mask across uneven illumination', () => {
    const gray = makeGray(120, 40, (x, y) => {
      const background = 170 + Math.floor((x / 119) * 70);
      const isBar = x >= 20 && x < 26 && y >= 8 && y < 32;
      const isBar2 = x >= 70 && x < 76 && y >= 8 && y < 32;
      return isBar || isBar2 ? 20 : background;
    });
    const mask = adaptiveInkMask(gray);
    expect(mask[20 * 120 + 22]).toBe(1);
    expect(mask[20 * 120 + 72]).toBe(1);
    expect(mask[2 * 120 + 2]).toBe(0);
    expect(mask[20 * 120 + 100]).toBe(0);
  });

  it('segments separated character columns into a canonical 520x112 strip', () => {
    const mask = new Uint8Array(640 * 160);
    for (let charIndex = 0; charIndex < 9; charIndex++) {
      const start = 30 + charIndex * 64;
      for (let y = 30; y < 130; y++) {
        for (let x = start; x < start + 34; x++) {
          const border = x < start + 5 || x >= start + 29 || y < 35 || y >= 125;
          if (border) mask[y * 640 + x] = 1;
        }
      }
    }
    const boxes = segmentCharacters(mask, 640, 160);
    expect(boxes.length).toBe(9);
    expect(boxes.every((box, index) => index === 0 || box.x > boxes[index - 1].x)).toBe(true);

    const plate = makePlateImage();
    const processed = preprocessRoiPixels(plate);
    expect(processed).not.toBeNull();
    expect(processed?.metrics.segmented).toBe(true);
    expect(processed?.metrics.plateBounds).not.toBeNull();
    expect(processed?.metrics.charCount).toBeGreaterThanOrEqual(4);
    expect(processed?.glyphs.length).toBe(processed?.metrics.charCount);
    expect(processed?.glyphs.every((glyph) => glyph.pixels.length === 32 * 32)).toBe(true);
    expect(processed?.glyphs.every((glyph) => glyph.pixels.some((value) => value > 0))).toBe(true);
    expect(processed?.plateImage.width).toBe(ROI_WIDTH);
    expect(processed?.plateImage.height).toBe(ROI_HEIGHT);
  });

  it('keeps segmented characters and glyphs after a plate divider including smaller region digits', () => {
    const plate = makeRgba(300, 70, (x, y) => {
      const inPlate = x >= 20 && x < 280 && y >= 8 && y < 62;
      if (!inPlate) return [45, 50, 55, 255];
      const divider = x >= 196 && x < 200;
      const mainBar = y >= 14 && y < 54 && x >= 32 && x < 196 && Math.floor((x - 32) / 28) % 2 === 0 && x % 28 < 14;
      const regionBar = y >= 20 && y < 52 && x >= 210 && x < 270 && Math.floor((x - 210) / 18) % 2 === 0 && x % 18 < 9;
      return divider || mainBar || regionBar ? [15, 15, 15, 255] : [235, 235, 230, 255];
    });
    const processed = preprocessRoiPixels(plate);
    expect(processed).not.toBeNull();
    expect(processed?.metrics.segmented).toBe(true);
    expect(processed?.glyphs.length).toBeGreaterThanOrEqual(6);
    expect(processed?.glyphs.length).toBe(processed?.metrics.charCount);
    const xs = processed!.glyphs.map((glyph) => glyph.box.x);
    expect(xs).toEqual([...xs].sort((a, b) => a - b));
    expect(processed?.plateImage.width).toBe(ROI_WIDTH);
    expect(processed?.plateImage.height).toBe(ROI_HEIGHT);
  });

  it('splits a wide run that merges region digits with a lower country band', () => {
    const width = 300;
    const height = 100;
    const mask = new Uint8Array(width * height);
    for (let digit = 0; digit < 4; digit++) {
      const start = 100 + digit * 30;
      for (let y = 20; y < 70; y++) {
        for (let x = start; x < start + 18; x++) mask[y * width + x] = 1;
      }
    }
    // Lower logo/country band joins all columns into one wide run.
    for (let y = 72; y < 86; y++) {
      for (let x = 100; x < 220; x++) mask[y * width + x] = 1;
    }
    const boxes = segmentCharacters(mask, width, height);
    expect(boxes.length).toBe(4);
    expect(boxes.map((box) => box.x)).toEqual([100, 130, 160, 190]);
    expect(boxes.every((box) => box.height >= 45)).toBe(true);
  });

  it('falls back safely when no plate component can be isolated', () => {
    const stripes = makeRgba(200, 50, (x) => {
      const value = Math.floor(x / 10) % 2 === 0 ? 20 : 230;
      return [value, value, value, 255];
    });
    const result = preprocessRoiPixels(stripes);
    expect(result).not.toBeNull();
    expect(result?.metrics.segmented).toBe(false);
    expect(result?.metrics.plateBounds).toBeNull();
    expect(result?.plateImage.width).toBe(ROI_WIDTH);
    expect(result?.plateImage.height).toBe(ROI_HEIGHT);
  });
});
