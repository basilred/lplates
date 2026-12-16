export const ROI_WIDTH = 520;
export const ROI_HEIGHT = 112;
export const ROI_ASPECT = ROI_WIDTH / ROI_HEIGHT;

const ASPECT_TOLERANCE = 0.002;
const ACTIVE_RANGE = 45;
const TRIM_PADDING = 2;
const MAX_TRIM_RATIO = 0.2;
const GRADIENT_THRESHOLD = 24;

export interface Rect {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface RgbaImage {
  data: Uint8ClampedArray;
  width: number;
  height: number;
}

export interface GrayImage {
  data: Uint8Array;
  width: number;
  height: number;
}

export interface TrimBounds {
  left: number;
  top: number;
  right: number;
  bottom: number;
}

export interface GateMetrics {
  stdDev: number;
  dynamicRange: number;
  edgeDensity: number;
}

export interface PreprocessMetrics {
  gate: GateMetrics;
  inkRatio: number;
  otsuThreshold: number;
  trimmed: boolean;
  bounds: TrimBounds;
}

export interface PreprocessResult {
  plateImage: RgbaImage;
  metrics: PreprocessMetrics;
}

// Calibrated conservatively on the Stage 0 corpus (ROI slices):
// positive frames have min stdDev ~22, p2-p98 range ~72, edgeDensity ~0.0035,
// inkRatio ~0.14..0.50; random detector backgrounds overlap those ranges, so
// the gate rejects uniform/low-contrast frames and false-stable stays the metric guard.
export const GATE_THRESHOLDS = {
  minStdDev: 6,
  minDynamicRange: 20,
  minEdgeDensity: 0.002,
  minInkRatio: 0.005,
  maxInkRatio: 0.7,
} as const;

const clamp = (value: number, min: number, max: number): number =>
  Math.min(max, Math.max(min, value));

/**
 * Maps the on-screen viewfinder to source video coordinates for object-fit: cover.
 * If the source already has ROI aspect (benchmark fixtures), the whole frame is used.
 */
export const computeSourceRoiRect = (
  videoWidth: number,
  videoHeight: number,
  videoRect: Rect,
  viewfinderRect?: Rect | null
): Rect => {
  if (videoWidth <= 0 || videoHeight <= 0) {
    return { x: 0, y: 0, width: 0, height: 0 };
  }

  const sourceAspect = videoWidth / videoHeight;
  if (Math.abs(sourceAspect - ROI_ASPECT) / ROI_ASPECT <= ASPECT_TOLERANCE) {
    return { x: 0, y: 0, width: videoWidth, height: videoHeight };
  }

  if (
    viewfinderRect &&
    viewfinderRect.width > 0 &&
    viewfinderRect.height > 0 &&
    videoRect.width > 0 &&
    videoRect.height > 0
  ) {
    const scale = Math.max(
      videoRect.width / videoWidth,
      videoRect.height / videoHeight
    );
    const renderedWidth = videoWidth * scale;
    const renderedHeight = videoHeight * scale;
    const offsetX = videoRect.x + (videoRect.width - renderedWidth) / 2;
    const offsetY = videoRect.y + (videoRect.height - renderedHeight) / 2;

    const rawX = (viewfinderRect.x - offsetX) / scale;
    const rawY = (viewfinderRect.y - offsetY) / scale;
    const rawWidth = viewfinderRect.width / scale;
    const rawHeight = viewfinderRect.height / scale;

    const x = clamp(rawX, 0, Math.max(0, videoWidth - 1));
    const y = clamp(rawY, 0, Math.max(0, videoHeight - 1));
    const right = clamp(rawX + rawWidth, x + 1, videoWidth);
    const bottom = clamp(rawY + rawHeight, y + 1, videoHeight);
    return {
      x,
      y,
      width: Math.max(1, right - x),
      height: Math.max(1, bottom - y),
    };
  }

  // Fallback: largest centered crop with the ROI aspect ratio.
  if (sourceAspect > ROI_ASPECT) {
    const width = videoHeight * ROI_ASPECT;
    return {
      x: (videoWidth - width) / 2,
      y: 0,
      width,
      height: videoHeight,
    };
  }
  const height = videoWidth / ROI_ASPECT;
  return {
    x: 0,
    y: (videoHeight - height) / 2,
    width: videoWidth,
    height,
  };
};

const toRect = (rect: DOMRect): Rect => ({
  x: rect.left,
  y: rect.top,
  width: rect.width,
  height: rect.height,
});

/**
 * Crops the current video frame through a 520x112 canvas.
 * Returns a 520x112 RGBA image, or null when the video/canvas is unavailable.
 */
export const extractRoiPixels = (
  video: HTMLVideoElement,
  viewfinder?: Element | null
): RgbaImage | null => {
  const videoWidth = video.videoWidth;
  const videoHeight = video.videoHeight;
  if (videoWidth <= 0 || videoHeight <= 0 || video.readyState < 2) {
    return null;
  }

  const videoRect = toRect(video.getBoundingClientRect());
  const viewfinderRect = viewfinder
    ? toRect(viewfinder.getBoundingClientRect())
    : null;
  const source = computeSourceRoiRect(
    videoWidth,
    videoHeight,
    videoRect,
    viewfinderRect
  );
  if (source.width <= 0 || source.height <= 0) {
    return null;
  }

  const canvas = document.createElement('canvas');
  canvas.width = ROI_WIDTH;
  canvas.height = ROI_HEIGHT;
  const context = canvas.getContext('2d');
  if (!context) {
    return null;
  }
  context.imageSmoothingEnabled = true;
  context.imageSmoothingQuality = 'high';
  context.drawImage(
    video,
    source.x,
    source.y,
    source.width,
    source.height,
    0,
    0,
    ROI_WIDTH,
    ROI_HEIGHT
  );
  const imageData = context.getImageData(0, 0, ROI_WIDTH, ROI_HEIGHT);
  return {
    data: new Uint8ClampedArray(imageData.data),
    width: imageData.width,
    height: imageData.height,
  };
};

export const toGrayscale = (image: RgbaImage): GrayImage => {
  const { width, height, data } = image;
  const gray = new Uint8Array(width * height);
  for (let index = 0; index < gray.length; index++) {
    const offset = index * 4;
    const red = data[offset];
    const green = data[offset + 1];
    const blue = data[offset + 2];
    gray[index] = Math.round(0.2126 * red + 0.7152 * green + 0.0722 * blue);
  }
  return { data: gray, width, height };
};

const histogram = (data: Uint8Array): Uint32Array => {
  const result = new Uint32Array(256);
  for (let index = 0; index < data.length; index++) {
    result[data[index]]++;
  }
  return result;
};

const percentileValue = (
  hist: Uint32Array,
  total: number,
  percentile: number
): number => {
  const target = total * percentile;
  let cumulative = 0;
  for (let value = 0; value < hist.length; value++) {
    cumulative += hist[value];
    if (cumulative >= target) return value;
  }
  return 255;
};

export const normalizeContrast = (gray: GrayImage): GrayImage => {
  const total = gray.data.length;
  if (total === 0) return { ...gray, data: new Uint8Array(0) };
  const hist = histogram(gray.data);
  const low = percentileValue(hist, total, 0.02);
  const high = percentileValue(hist, total, 0.98);
  if (high - low < 2) {
    return { data: new Uint8Array(gray.data), width: gray.width, height: gray.height };
  }
  const scale = 255 / (high - low);
  const normalized = new Uint8Array(total);
  for (let index = 0; index < total; index++) {
    normalized[index] = Math.round(clamp((gray.data[index] - low) * scale, 0, 255));
  }
  return { data: normalized, width: gray.width, height: gray.height };
};

export const trimUniformBorders = (
  gray: GrayImage,
  maxRatio = MAX_TRIM_RATIO
): { image: GrayImage; bounds: TrimBounds; trimmed: boolean } => {
  const { width, height, data } = gray;
  const full: TrimBounds = { left: 0, top: 0, right: width, bottom: height };
  if (width <= 0 || height <= 0) {
    return { image: gray, bounds: full, trimmed: false };
  }

  const rowActive = new Array<boolean>(height).fill(false);
  const colMin = new Array<number>(width).fill(255);
  const colMax = new Array<number>(width).fill(0);
  let firstRow = -1;
  let lastRow = -1;

  for (let y = 0; y < height; y++) {
    const rowOffset = y * width;
    let min = 255;
    let max = 0;
    for (let x = 0; x < width; x++) {
      const value = data[rowOffset + x];
      if (value < min) min = value;
      if (value > max) max = value;
      if (value < colMin[x]) colMin[x] = value;
      if (value > colMax[x]) colMax[x] = value;
    }
    if (max - min >= ACTIVE_RANGE) {
      rowActive[y] = true;
      if (firstRow < 0) firstRow = y;
      lastRow = y;
    }
  }

  let firstCol = -1;
  let lastCol = -1;
  for (let x = 0; x < width; x++) {
    if (colMax[x] - colMin[x] >= ACTIVE_RANGE) {
      if (firstCol < 0) firstCol = x;
      lastCol = x;
    }
  }

  if (firstRow < 0 || lastRow < 0 || firstCol < 0 || lastCol < 0) {
    return { image: gray, bounds: full, trimmed: false };
  }

  const maxTrimX = Math.floor(width * maxRatio);
  const maxTrimY = Math.floor(height * maxRatio);
  let left = Math.max(0, firstCol - TRIM_PADDING);
  let top = Math.max(0, firstRow - TRIM_PADDING);
  let right = Math.min(width, lastCol + 1 + TRIM_PADDING);
  let bottom = Math.min(height, lastRow + 1 + TRIM_PADDING);

  left = Math.min(left, maxTrimX);
  top = Math.min(top, maxTrimY);
  right = Math.max(right, width - maxTrimX);
  bottom = Math.max(bottom, height - maxTrimY);

  if (left === 0 && top === 0 && right === width && bottom === height) {
    return { image: gray, bounds: full, trimmed: false };
  }

  const cropWidth = right - left;
  const cropHeight = bottom - top;
  const cropped = new Uint8Array(cropWidth * cropHeight);
  for (let y = 0; y < cropHeight; y++) {
    const sourceStart = (top + y) * width + left;
    cropped.set(data.subarray(sourceStart, sourceStart + cropWidth), y * cropWidth);
  }
  return {
    image: { data: cropped, width: cropWidth, height: cropHeight },
    bounds: { left, top, right, bottom },
    trimmed: true,
  };
};

export const resizeGray = (
  gray: GrayImage,
  targetWidth: number,
  targetHeight: number
): GrayImage => {
  if (
    gray.width === targetWidth &&
    gray.height === targetHeight
  ) {
    return { data: new Uint8Array(gray.data), width: targetWidth, height: targetHeight };
  }
  if (gray.width <= 0 || gray.height <= 0 || targetWidth <= 0 || targetHeight <= 0) {
    return { data: new Uint8Array(0), width: targetWidth, height: targetHeight };
  }
  const output = new Uint8Array(targetWidth * targetHeight);
  const scaleX = gray.width / targetWidth;
  const scaleY = gray.height / targetHeight;
  for (let y = 0; y < targetHeight; y++) {
    const sourceY = clamp((y + 0.5) * scaleY - 0.5, 0, gray.height - 1);
    const y0 = Math.floor(sourceY);
    const y1 = Math.min(gray.height - 1, y0 + 1);
    const fy = sourceY - y0;
    for (let x = 0; x < targetWidth; x++) {
      const sourceX = clamp((x + 0.5) * scaleX - 0.5, 0, gray.width - 1);
      const x0 = Math.floor(sourceX);
      const x1 = Math.min(gray.width - 1, x0 + 1);
      const fx = sourceX - x0;
      const top = gray.data[y0 * gray.width + x0] * (1 - fx) + gray.data[y0 * gray.width + x1] * fx;
      const bottom = gray.data[y1 * gray.width + x0] * (1 - fx) + gray.data[y1 * gray.width + x1] * fx;
      output[y * targetWidth + x] = Math.round(top * (1 - fy) + bottom * fy);
    }
  }
  return { data: output, width: targetWidth, height: targetHeight };
};

export const otsuThreshold = (gray: GrayImage): number => {
  const total = gray.data.length;
  if (total === 0) return 127;
  const hist = histogram(gray.data);
  let sumAll = 0;
  for (let value = 0; value < 256; value++) sumAll += value * hist[value];

  let sumBackground = 0;
  let weightBackground = 0;
  let bestVariance = -1;
  let threshold = 127;

  for (let value = 0; value < 256; value++) {
    weightBackground += hist[value];
    if (weightBackground === 0) continue;
    const weightForeground = total - weightBackground;
    if (weightForeground === 0) break;
    sumBackground += value * hist[value];
    const meanBackground = sumBackground / weightBackground;
    const meanForeground = (sumAll - sumBackground) / weightForeground;
    const variance =
      weightBackground *
      weightForeground *
      (meanBackground - meanForeground) *
      (meanBackground - meanForeground);
    if (variance > bestVariance) {
      bestVariance = variance;
      threshold = value;
    }
  }
  return threshold;
};

export const computeGateMetrics = (gray: GrayImage): GateMetrics => {
  const { width, height, data } = gray;
  const total = data.length;
  if (total === 0) {
    return { stdDev: 0, dynamicRange: 0, edgeDensity: 0 };
  }

  let sum = 0;
  let sumSquares = 0;
  for (let index = 0; index < total; index++) {
    const value = data[index];
    sum += value;
    sumSquares += value * value;
  }
  const mean = sum / total;
  const variance = Math.max(0, sumSquares / total - mean * mean);
  const stdDev = Math.sqrt(variance);

  const hist = histogram(data);
  const low = percentileValue(hist, total, 0.02);
  const high = percentileValue(hist, total, 0.98);

  let edges = 0;
  let comparisons = 0;
  for (let y = 0; y < height; y++) {
    const row = y * width;
    for (let x = 0; x < width; x++) {
      const value = data[row + x];
      if (x + 1 < width) {
        comparisons++;
        if (Math.abs(value - data[row + x + 1]) >= GRADIENT_THRESHOLD) edges++;
      }
      if (y + 1 < height) {
        comparisons++;
        if (Math.abs(value - data[row + width + x]) >= GRADIENT_THRESHOLD) edges++;
      }
    }
  }
  return {
    stdDev,
    dynamicRange: high - low,
    edgeDensity: comparisons > 0 ? edges / comparisons : 0,
  };
};

export const binarizeOtsu = (
  gray: GrayImage,
  threshold: number
): { image: GrayImage; inkRatio: number } => {
  const total = gray.data.length;
  if (total === 0) {
    return { image: { data: new Uint8Array(0), width: gray.width, height: gray.height }, inkRatio: 0 };
  }
  let darkCount = 0;
  for (let index = 0; index < total; index++) {
    if (gray.data[index] <= threshold) darkCount++;
  }
  const lightCount = total - darkCount;

  // The ROI can contain a large dark background outside the plate, so global
  // majority is unreliable. Use the center of the frame (where the plate sits)
  // to decide which class is the background that must become white.
  const centerX0 = Math.floor(gray.width * 0.25);
  const centerX1 = Math.max(centerX0 + 1, Math.ceil(gray.width * 0.75));
  const centerY0 = Math.floor(gray.height * 0.25);
  const centerY1 = Math.max(centerY0 + 1, Math.ceil(gray.height * 0.75));
  let centerDark = 0;
  let centerLight = 0;
  for (let y = centerY0; y < Math.min(gray.height, centerY1); y++) {
    const row = y * gray.width;
    for (let x = centerX0; x < Math.min(gray.width, centerX1); x++) {
      if (gray.data[row + x] > threshold) centerLight++;
      else centerDark++;
    }
  }
  const centerMostlyLight = centerLight >= centerDark;

  const output = new Uint8Array(total);
  for (let index = 0; index < total; index++) {
    const isLight = gray.data[index] > threshold;
    output[index] = isLight === centerMostlyLight ? 255 : 0;
  }
  return {
    image: { data: output, width: gray.width, height: gray.height },
    inkRatio: Math.min(darkCount, lightCount) / total,
  };
};

const passesGate = (metrics: GateMetrics, inkRatio: number): boolean =>
  metrics.stdDev >= GATE_THRESHOLDS.minStdDev &&
  metrics.dynamicRange >= GATE_THRESHOLDS.minDynamicRange &&
  metrics.edgeDensity >= GATE_THRESHOLDS.minEdgeDensity &&
  inkRatio >= GATE_THRESHOLDS.minInkRatio &&
  inkRatio <= GATE_THRESHOLDS.maxInkRatio;

const grayToRgba = (gray: GrayImage): RgbaImage => {
  const data = new Uint8ClampedArray(gray.width * gray.height * 4);
  for (let index = 0; index < gray.data.length; index++) {
    const value = gray.data[index];
    const offset = index * 4;
    data[offset] = value;
    data[offset + 1] = value;
    data[offset + 2] = value;
    data[offset + 3] = 255;
  }
  return { data, width: gray.width, height: gray.height };
};

/**
 * Pure preprocessing pipeline: grayscale -> gate metrics -> contrast/trim/resize -> Otsu.
 * Returns null when the text gate rejects the frame.
 */
export const preprocessRoiPixels = (image: RgbaImage): PreprocessResult | null => {
  if (image.width <= 0 || image.height <= 0) return null;
  const gray = toGrayscale(image);
  const gate = computeGateMetrics(gray);
  if (
    gate.stdDev < GATE_THRESHOLDS.minStdDev ||
    gate.dynamicRange < GATE_THRESHOLDS.minDynamicRange ||
    gate.edgeDensity < GATE_THRESHOLDS.minEdgeDensity
  ) {
    return null;
  }

  const normalized = normalizeContrast(gray);
  const trimmed = trimUniformBorders(normalized);
  const resized = resizeGray(trimmed.image, ROI_WIDTH, ROI_HEIGHT);
  const threshold = otsuThreshold(resized);
  const binary = binarizeOtsu(resized, threshold);
  if (!passesGate(gate, binary.inkRatio)) {
    return null;
  }

  return {
    plateImage: grayToRgba(binary.image),
    metrics: {
      gate,
      inkRatio: binary.inkRatio,
      otsuThreshold: threshold,
      trimmed: trimmed.trimmed,
      bounds: trimmed.bounds,
    },
  };
};

/**
 * Full browser pipeline: viewfinder ROI -> 520x112 prepared ImageData (or null if gated out).
 */
export const prepareVideoFrame = (
  video: HTMLVideoElement,
  viewfinder?: Element | null
): ImageData | null => {
  const roi = extractRoiPixels(video, viewfinder);
  if (!roi) return null;
  const result = preprocessRoiPixels(roi);
  if (!result) return null;
  return new ImageData(
    new Uint8ClampedArray(result.plateImage.data),
    result.plateImage.width,
    result.plateImage.height
  );
};
