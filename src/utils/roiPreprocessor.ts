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
  plateBounds: TrimBounds | null;
  segmented: boolean;
  charCount: number;
}

export interface CharacterBox {
  x: number;
  y: number;
  width: number;
  height: number;
}

export interface Glyph {
  box: CharacterBox;
  pixels: Float32Array;
}

export interface PreprocessResult {
  plateImage: RgbaImage;
  glyphs: Glyph[];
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

const centerIsMostlyLight = (gray: GrayImage, threshold: number): boolean => {
  const x0 = Math.floor(gray.width * 0.25);
  const x1 = Math.max(x0 + 1, Math.ceil(gray.width * 0.75));
  const y0 = Math.floor(gray.height * 0.25);
  const y1 = Math.max(y0 + 1, Math.ceil(gray.height * 0.75));
  let dark = 0;
  let light = 0;
  for (let y = y0; y < Math.min(gray.height, y1); y++) {
    const row = y * gray.width;
    for (let x = x0; x < Math.min(gray.width, x1); x++) {
      if (gray.data[row + x] > threshold) light++;
      else dark++;
    }
  }
  return light >= dark;
};

export const polarizeLightBackground = (gray: GrayImage): GrayImage => {
  const threshold = otsuThreshold(gray);
  if (centerIsMostlyLight(gray, threshold)) {
    return { data: new Uint8Array(gray.data), width: gray.width, height: gray.height };
  }
  const inverted = new Uint8Array(gray.data.length);
  for (let index = 0; index < gray.data.length; index++) {
    inverted[index] = 255 - gray.data[index];
  }
  return { data: inverted, width: gray.width, height: gray.height };
};

export const findPlateBounds = (gray: GrayImage): TrimBounds | null => {
  const { width, height, data } = gray;
  const total = width * height;
  if (total === 0) return null;
  const threshold = otsuThreshold(gray);
  const bright = new Uint8Array(total);
  for (let index = 0; index < total; index++) {
    bright[index] = data[index] > threshold ? 1 : 0;
  }

  interface Component {
    area: number;
    left: number;
    top: number;
    right: number;
    bottom: number;
    touchesBorder: boolean;
  }

  const visited = new Uint8Array(total);
  const components: Component[] = [];
  const stack = new Int32Array(total);

  for (let start = 0; start < total; start++) {
    if (!bright[start] || visited[start]) continue;
    let stackSize = 0;
    stack[stackSize++] = start;
    visited[start] = 1;
    let area = 0;
    let left = width;
    let top = height;
    let right = -1;
    let bottom = -1;
    let touchesBorder = false;

    while (stackSize > 0) {
      const index = stack[--stackSize];
      const x = index % width;
      const y = Math.floor(index / width);
      area++;
      if (x < left) left = x;
      if (x > right) right = x;
      if (y < top) top = y;
      if (y > bottom) bottom = y;
      if (x === 0 || y === 0 || x === width - 1 || y === height - 1) {
        touchesBorder = true;
      }

      if (x + 1 < width) {
        const next = index + 1;
        if (bright[next] && !visited[next]) {
          visited[next] = 1;
          stack[stackSize++] = next;
        }
      }
      if (x > 0) {
        const next = index - 1;
        if (bright[next] && !visited[next]) {
          visited[next] = 1;
          stack[stackSize++] = next;
        }
      }
      if (y + 1 < height) {
        const next = index + width;
        if (bright[next] && !visited[next]) {
          visited[next] = 1;
          stack[stackSize++] = next;
        }
      }
      if (y > 0) {
        const next = index - width;
        if (bright[next] && !visited[next]) {
          visited[next] = 1;
          stack[stackSize++] = next;
        }
      }
    }

    components.push({
      area,
      left,
      top,
      right: right + 1,
      bottom: bottom + 1,
      touchesBorder,
    });
  }

  const candidates = components.filter((component) => {
    const componentWidth = component.right - component.left;
    const componentHeight = component.bottom - component.top;
    const centerX = (component.left + component.right) / 2;
    const centerY = (component.top + component.bottom) / 2;
    return (
      !component.touchesBorder &&
      component.area >= total * 0.004 &&
      componentHeight >= height * 0.22 &&
      componentWidth >= width * 0.015 &&
      centerX >= width * 0.08 &&
      centerX <= width * 0.92 &&
      centerY >= height * 0.22 &&
      centerY <= height * 0.78
    );
  });
  if (candidates.length === 0) return null;

  candidates.sort((a, b) => b.area - a.area);
  const main = candidates[0];
  const plate: TrimBounds = {
    left: main.left,
    top: main.top,
    right: main.right,
    bottom: main.bottom,
  };

  for (let index = 1; index < candidates.length; index++) {
    const other = candidates[index];
    const verticalOverlap =
      Math.min(plate.bottom, other.bottom) - Math.max(plate.top, other.top);
    const minHeight = Math.min(
      plate.bottom - plate.top,
      other.bottom - other.top
    );
    const horizontalGap = Math.max(
      plate.left - other.right,
      other.left - plate.right,
      0
    );
    if (verticalOverlap >= minHeight * 0.5 && horizontalGap <= width * 0.15) {
      plate.left = Math.min(plate.left, other.left);
      plate.top = Math.min(plate.top, other.top);
      plate.right = Math.max(plate.right, other.right);
      plate.bottom = Math.max(plate.bottom, other.bottom);
    }
  }

  // The bright component bbox already follows the light plate field; do not
  // pad it with dark frame pixels, otherwise they merge all columns in the
  // projection step.
  if (
    plate.right - plate.left < width * 0.25 ||
    plate.bottom - plate.top < height * 0.25
  ) {
    return null;
  }
  return plate;
};

export const cropGray = (gray: GrayImage, bounds: TrimBounds): GrayImage => {
  const width = bounds.right - bounds.left;
  const height = bounds.bottom - bounds.top;
  if (width <= 0 || height <= 0) {
    return { data: new Uint8Array(0), width: 0, height: 0 };
  }
  const output = new Uint8Array(width * height);
  for (let y = 0; y < height; y++) {
    const sourceStart = (bounds.top + y) * gray.width + bounds.left;
    output.set(gray.data.subarray(sourceStart, sourceStart + width), y * width);
  }
  return { data: output, width, height };
};

export const adaptiveInkMask = (
  gray: GrayImage,
  radius = 12,
  offset = 15
): Uint8Array => {
  const { width, height, data } = gray;
  const mask = new Uint8Array(width * height);
  if (width <= 0 || height <= 0) return mask;
  const stride = width + 1;
  const integral = new Int32Array(stride * (height + 1));
  for (let y = 0; y < height; y++) {
    let rowSum = 0;
    const row = y * width;
    for (let x = 0; x < width; x++) {
      rowSum += data[row + x];
      integral[(y + 1) * stride + (x + 1)] =
        integral[y * stride + (x + 1)] + rowSum;
    }
  }
  for (let y = 0; y < height; y++) {
    const y0 = Math.max(0, y - radius);
    const y1 = Math.min(height, y + radius + 1);
    for (let x = 0; x < width; x++) {
      const x0 = Math.max(0, x - radius);
      const x1 = Math.min(width, x + radius + 1);
      const sum =
        integral[y1 * stride + x1] -
        integral[y0 * stride + x1] -
        integral[y1 * stride + x0] +
        integral[y0 * stride + x0];
      const mean = sum / ((x1 - x0) * (y1 - y0));
      if (data[y * width + x] < mean - offset) {
        mask[y * width + x] = 1;
      }
    }
  }
  return mask;
};

export const clearMaskBorder = (
  mask: Uint8Array,
  width: number,
  height: number
): Uint8Array => {
  const result = new Uint8Array(mask);
  const marginX = Math.max(1, Math.round(width * 0.015));
  const marginY = Math.max(1, Math.round(height * 0.06));
  for (let y = 0; y < height; y++) {
    const row = y * width;
    const inVerticalMargin = y < marginY || y >= height - marginY;
    for (let x = 0; x < width; x++) {
      if (inVerticalMargin || x < marginX || x >= width - marginX) {
        result[row + x] = 0;
      }
    }
  }
  return result;
};

export const segmentCharacters = (
  mask: Uint8Array,
  width: number,
  height: number
): CharacterBox[] => {
  if (width <= 0 || height <= 0) return [];
  const columnInk = new Uint16Array(width);
  for (let y = 0; y < height; y++) {
    const row = y * width;
    for (let x = 0; x < width; x++) {
      if (mask[row + x]) columnInk[x]++;
    }
  }
  const minColumnInk = Math.max(2, Math.round(height * 0.02));
  const runs: Array<{ start: number; end: number }> = [];
  let runStart = -1;
  for (let x = 0; x <= width; x++) {
    const active = x < width && columnInk[x] >= minColumnInk;
    if (active && runStart < 0) {
      runStart = x;
    } else if (!active && runStart >= 0) {
      runs.push({ start: runStart, end: x });
      runStart = -1;
    }
  }

  const boxes: CharacterBox[] = [];
  const addBox = (x0: number, x1: number, topLimit: number) => {
    let minY = height;
    let maxY = -1;
    for (let x = x0; x < x1; x++) {
      for (let y = 0; y < topLimit; y++) {
        if (mask[y * width + x]) {
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        }
      }
    }
    if (maxY < minY) return;
    const boxWidth = x1 - x0;
    const boxHeight = maxY - minY + 1;
    const aspect = boxWidth / Math.max(1, boxHeight);
    if (
      boxHeight < height * 0.18 ||
      boxHeight > height * 0.98 ||
      boxWidth < Math.max(2, height * 0.02) ||
      aspect < 0.08 ||
      aspect > 1.6
    ) {
      return;
    }
    boxes.push({ x: x0, y: minY, width: boxWidth, height: boxHeight });
  };

  for (const run of runs) {
    let minY = height;
    let maxY = -1;
    for (let x = run.start; x < run.end; x++) {
      for (let y = 0; y < height; y++) {
        if (mask[y * width + x]) {
          if (y < minY) minY = y;
          if (y > maxY) maxY = y;
        }
      }
    }
    if (maxY < minY) continue;
    const boxWidth = run.end - run.start;
    const boxHeight = maxY - minY + 1;
    const aspect = boxWidth / Math.max(1, boxHeight);
    if (aspect > 1.0 && boxWidth > Math.max(8, height * 0.05)) {
      const rowInk = new Array<number>(boxHeight).fill(0);
      for (let y = minY; y <= maxY; y++) {
        let ink = 0;
        for (let x = run.start; x < run.end; x++) {
          if (mask[y * width + x]) ink++;
        }
        rowInk[y - minY] = ink;
      }
      const gapThreshold = Math.max(1, Math.round(boxWidth * 0.02));
      const searchStart = minY + Math.max(1, Math.round(boxHeight * 0.35));
      const searchEnd = minY + Math.max(1, Math.round(boxHeight * 0.85));
      let topLimit = -1;
      for (let y = searchStart; y < Math.min(searchEnd, maxY); y++) {
        if (rowInk[y - minY] <= gapThreshold) {
          topLimit = y;
          break;
        }
      }
      if (topLimit < 0 && aspect > 1.6) {
        topLimit = Math.min(height, minY + Math.max(1, Math.round(boxHeight * 0.78)));
      }
      if (topLimit > minY + 4) {
        const subMinInk = Math.max(1, Math.round((topLimit - minY) * 0.04));
        const subRuns: Array<{ start: number; end: number }> = [];
        let subStart = -1;
        for (let x = run.start; x <= run.end; x++) {
          let ink = 0;
          if (x < run.end) {
            for (let y = minY; y < topLimit; y++) {
              if (mask[y * width + x]) ink++;
            }
          }
          const active = x < run.end && ink >= subMinInk;
          if (active && subStart < 0) subStart = x;
          else if (!active && subStart >= 0) {
            subRuns.push({ start: subStart, end: x });
            subStart = -1;
          }
        }
        if (subRuns.length > 1) {
          for (const subRun of subRuns) {
            addBox(subRun.start, subRun.end, topLimit);
          }
          continue;
        }
      }
    }
    addBox(run.start, run.end, height);
  }
  boxes.sort((a, b) => a.x - b.x);
  return boxes;
};

const GLYPH_SIZE = 32;

const buildGlyph = (
  mask: Uint8Array,
  workWidth: number,
  box: CharacterBox
): Glyph => {
  const pixels = new Float32Array(GLYPH_SIZE * GLYPH_SIZE);
  const padding = 2;
  const available = GLYPH_SIZE - padding * 2;
  const scale = Math.min(available / box.width, available / box.height);
  const targetWidth = Math.max(1, Math.round(box.width * scale));
  const targetHeight = Math.max(1, Math.round(box.height * scale));
  const offsetX = Math.floor((GLYPH_SIZE - targetWidth) / 2);
  const offsetY = Math.floor((GLYPH_SIZE - targetHeight) / 2);
  for (let y = 0; y < targetHeight; y++) {
    const sourceY = box.y + Math.min(box.height - 1, Math.floor((y * box.height) / targetHeight));
    for (let x = 0; x < targetWidth; x++) {
      const sourceX = box.x + Math.min(box.width - 1, Math.floor((x * box.width) / targetWidth));
      if (mask[sourceY * workWidth + sourceX]) {
        pixels[(offsetY + y) * GLYPH_SIZE + offsetX + x] = 1;
      }
    }
  }
  return { box, pixels };
};

const buildGlyphs = (
  mask: Uint8Array,
  workWidth: number,
  boxes: CharacterBox[]
): Glyph[] => boxes.map((box) => buildGlyph(mask, workWidth, box));

const selectSignificantBoxes = (
  boxes: CharacterBox[]
): CharacterBox[] => {
  if (boxes.length < 4) return boxes;
  const heights = boxes.map((box) => box.height).sort((a, b) => a - b);
  const medianHeight = heights[Math.floor(heights.length / 2)];
  // Full-height vertical lines (plate frame/divider/country stripe) are much
  // taller than characters; drop them before choosing size thresholds.
  const withoutLines = boxes.filter((box) => box.height <= medianHeight * 1.35);
  const candidates = withoutLines.length >= 4 ? withoutLines : boxes;
  const maxHeight = Math.max(...candidates.map((box) => box.height));
  const filtered = candidates.filter((box) => box.height >= maxHeight * 0.27);
  return filtered.length >= 4 ? filtered : candidates;
};

const otsuInkMask = (gray: GrayImage, threshold: number): Uint8Array => {
  const mask = new Uint8Array(gray.data.length);
  for (let index = 0; index < gray.data.length; index++) {
    if (gray.data[index] <= threshold) mask[index] = 1;
  }
  return mask;
};

interface SegmentationAttempt {
  mask: Uint8Array;
  boxes: CharacterBox[];
}

const segmentPlateWork = (work: GrayImage): SegmentationAttempt | null => {
  const attempts: Uint8Array[] = [
    adaptiveInkMask(work, 12, 15),
    adaptiveInkMask(work, 18, 10),
    otsuInkMask(work, otsuThreshold(work)),
  ];
  let best: (SegmentationAttempt & { score: number }) | null = null;
  for (const rawMask of attempts) {
    const mask = clearMaskBorder(rawMask, work.width, work.height);
    const boxes = selectSignificantBoxes(
      segmentCharacters(mask, work.width, work.height)
    );
    if (boxes.length < 4) continue;
    const first = boxes[0];
    const last = boxes[boxes.length - 1];
    const span = last.x + last.width - first.x;
    const score = span + boxes.length * 4;
    if (!best || score > best.score) {
      best = { mask, boxes, score };
    }
  }
  return best ? { mask: best.mask, boxes: best.boxes } : null;
};

const buildSegmentedStrip = (
  mask: Uint8Array,
  workWidth: number,
  boxes: CharacterBox[]
): { image: RgbaImage; inkRatio: number } => {
  const data = new Uint8ClampedArray(ROI_WIDTH * ROI_HEIGHT * 4);
  for (let index = 0; index < ROI_WIDTH * ROI_HEIGHT; index++) {
    const offset = index * 4;
    data[offset] = 255;
    data[offset + 1] = 255;
    data[offset + 2] = 255;
    data[offset + 3] = 255;
  }
  if (boxes.length === 0) return { image: { data, width: ROI_WIDTH, height: ROI_HEIGHT }, inkRatio: 0 };

  const padding = 8;
  const targetHeight = 80;
  let widths = boxes.map((box) => Math.max(1, Math.round((box.width * targetHeight) / box.height)));
  let totalWidth =
    2 * padding + widths.reduce((sum, value) => sum + value, 0) + padding * (boxes.length - 1);
  let charHeight = targetHeight;
  if (totalWidth > ROI_WIDTH) {
    const available = ROI_WIDTH - 2 * padding - padding * (boxes.length - 1);
    const currentWidths = widths.reduce((sum, value) => sum + value, 0);
    const factor = Math.max(0.1, available / Math.max(1, currentWidths));
    charHeight = Math.max(16, Math.floor(targetHeight * factor));
    widths = boxes.map((box) => Math.max(1, Math.round((box.width * charHeight) / box.height)));
    totalWidth =
      2 * padding + widths.reduce((sum, value) => sum + value, 0) + padding * (boxes.length - 1);
    if (totalWidth > ROI_WIDTH) {
      const squeeze = (ROI_WIDTH - 2 * padding - padding * (boxes.length - 1)) /
        Math.max(1, widths.reduce((sum, value) => sum + value, 0));
      charHeight = Math.max(12, Math.floor(charHeight * squeeze));
      widths = boxes.map((box) => Math.max(1, Math.floor((box.width * charHeight) / box.height)));
    }
  }

  const finalTotal =
    2 * padding + widths.reduce((sum, value) => sum + value, 0) + padding * (boxes.length - 1);
  let cursorX = Math.max(padding, Math.floor((ROI_WIDTH - finalTotal) / 2));
  const top = Math.floor((ROI_HEIGHT - charHeight) / 2);
  let inkPixels = 0;

  for (let boxIndex = 0; boxIndex < boxes.length; boxIndex++) {
    const box = boxes[boxIndex];
    const targetWidth = widths[boxIndex];
    for (let dy = 0; dy < charHeight; dy++) {
      const sourceY = box.y + Math.min(box.height - 1, Math.floor(((dy + 0.5) * box.height) / charHeight));
      for (let dx = 0; dx < targetWidth; dx++) {
        const sourceX = box.x + Math.min(box.width - 1, Math.floor(((dx + 0.5) * box.width) / targetWidth));
        if (mask[sourceY * workWidth + sourceX]) {
          const px = cursorX + dx;
          const py = top + dy;
          if (px >= 0 && px < ROI_WIDTH && py >= 0 && py < ROI_HEIGHT) {
            const offset = (py * ROI_WIDTH + px) * 4;
            data[offset] = 0;
            data[offset + 1] = 0;
            data[offset + 2] = 0;
            inkPixels++;
          }
        }
      }
    }
    cursorX += targetWidth + padding;
  }

  return {
    image: { data, width: ROI_WIDTH, height: ROI_HEIGHT },
    inkRatio: inkPixels / (ROI_WIDTH * ROI_HEIGHT),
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
 * Pure preprocessing pipeline: grayscale -> gate -> contrast -> plate isolation ->
 * adaptive threshold -> character projection strip (with safe fallback).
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
  const polarized = polarizeLightBackground(normalized);
  const plateBounds = findPlateBounds(polarized);

  if (plateBounds) {
    const cropped = cropGray(polarized, plateBounds);
    const workHeight = 160;
    const workWidth = Math.min(1200, Math.max(160, Math.round((cropped.width * workHeight) / cropped.height)));
    const work = resizeGray(cropped, workWidth, workHeight);
    const segmentation = segmentPlateWork(work);
    if (segmentation) {
      const { mask, boxes } = segmentation;
      const strip = buildSegmentedStrip(mask, work.width, boxes);
      if (passesGate(gate, strip.inkRatio)) {
        return {
          plateImage: strip.image,
          glyphs: buildGlyphs(mask, work.width, boxes),
          metrics: {
            gate,
            inkRatio: strip.inkRatio,
            otsuThreshold: otsuThreshold(work),
            trimmed: true,
            bounds: plateBounds,
            plateBounds,
            segmented: true,
            charCount: boxes.length,
          },
        };
      }
    }
  }

  const trimmed = trimUniformBorders(normalized);
  const resized = resizeGray(trimmed.image, ROI_WIDTH, ROI_HEIGHT);
  const threshold = otsuThreshold(resized);
  const binary = binarizeOtsu(resized, threshold);
  if (!passesGate(gate, binary.inkRatio)) {
    return null;
  }

  return {
    plateImage: grayToRgba(binary.image),
    glyphs: [],
    metrics: {
      gate,
      inkRatio: binary.inkRatio,
      otsuThreshold: threshold,
      trimmed: trimmed.trimmed || plateBounds !== null,
      bounds: trimmed.bounds,
      plateBounds,
      segmented: false,
      charCount: 0,
    },
  };
};

export interface PreparedFrame {
  plateImage: ImageData;
  glyphs: Glyph[];
  metrics: PreprocessMetrics;
}

/**
 * Full browser pipeline: viewfinder ROI -> prepared ImageData + normalized glyphs.
 */
export const prepareVideoFrame = (
  video: HTMLVideoElement,
  viewfinder?: Element | null
): PreparedFrame | null => {
  const roi = extractRoiPixels(video, viewfinder);
  if (!roi) return null;
  const result = preprocessRoiPixels(roi);
  if (!result) return null;
  return {
    plateImage: new ImageData(
      new Uint8ClampedArray(result.plateImage.data),
      result.plateImage.width,
      result.plateImage.height
    ),
    glyphs: result.glyphs,
    metrics: result.metrics,
  };
};
