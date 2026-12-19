import { CHAR_CLASSES, MINI_CNN_MODEL } from '../models/charMiniCnnModel';
import type { Glyph } from './roiPreprocessor';

const INPUT_SIZE = 32;
const IMAGE_PIXELS = INPUT_SIZE * INPUT_SIZE;
const CONV1 = 16;
const CONV2 = 32;
const CONV3 = 48;
const DENSE1 = 128;

export interface CharRecognition {
  classId: number;
  char: string;
  confidence: number;
  probabilities: Float32Array;
}

export interface CharTopClass {
  classId: number;
  char: string;
  confidence: number;
}

export interface GlyphSequenceRecognition {
  text: string;
  confidence: number;
  minConfidence: number;
  chars: CharRecognition[];
}

interface DecodedModel {
  conv1Weight: Float32Array;
  conv1Bias: Float32Array;
  conv2Weight: Float32Array;
  conv2Bias: Float32Array;
  conv3Weight: Float32Array;
  conv3Bias: Float32Array;
  dense1Weight: Float32Array;
  dense1Bias: Float32Array;
  dense2Weight: Float32Array;
  dense2Bias: Float32Array;
}

const decodeQuantized = (data: string, scale: number, count: number): Float32Array => {
  const binary = atob(data);
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index++) bytes[index] = binary.charCodeAt(index);
  const signed = new Int8Array(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const result = new Float32Array(count);
  for (let index = 0; index < count; index++) result[index] = signed[index] * scale;
  return result;
};

let cachedModel: DecodedModel | null = null;

const getModel = (): DecodedModel => {
  if (cachedModel) return cachedModel;
  const model = MINI_CNN_MODEL;
  cachedModel = {
    conv1Weight: decodeQuantized(model.conv1.data, model.conv1.scale, CONV1 * 1 * 9),
    conv1Bias: Float32Array.from(model.biases.conv1),
    conv2Weight: decodeQuantized(model.conv2.data, model.conv2.scale, CONV2 * CONV1 * 9),
    conv2Bias: Float32Array.from(model.biases.conv2),
    conv3Weight: decodeQuantized(model.conv3.data, model.conv3.scale, CONV3 * CONV2 * 9),
    conv3Bias: Float32Array.from(model.biases.conv3),
    dense1Weight: decodeQuantized(model.dense1.data, model.dense1.scale, 4 * 4 * CONV3 * DENSE1),
    dense1Bias: Float32Array.from(model.biases.dense1),
    dense2Weight: decodeQuantized(model.dense2.data, model.dense2.scale, DENSE1 * CHAR_CLASSES.length),
    dense2Bias: Float32Array.from(model.biases.dense2),
  };
  return cachedModel;
};

const conv3x3 = (
  input: Float32Array,
  height: number,
  width: number,
  inChannels: number,
  weight: Float32Array,
  bias: Float32Array,
  outChannels: number,
  applyRelu: boolean
): Float32Array => {
  const output = new Float32Array(height * width * outChannels);
  for (let oc = 0; oc < outChannels; oc++) {
    const weightChannel = oc * inChannels * 9;
    const biasValue = bias[oc];
    for (let y = 0; y < height; y++) {
      for (let x = 0; x < width; x++) {
        let sum = biasValue;
        for (let ic = 0; ic < inChannels; ic++) {
          const kernel = weightChannel + ic * 9;
          for (let ky = 0; ky < 3; ky++) {
            const iy = y + ky - 1;
            if (iy < 0 || iy >= height) continue;
            for (let kx = 0; kx < 3; kx++) {
              const ix = x + kx - 1;
              if (ix < 0 || ix >= width) continue;
              sum += input[(iy * width + ix) * inChannels + ic] * weight[kernel + ky * 3 + kx];
            }
          }
        }
        if (applyRelu && sum < 0) sum = 0;
        output[(y * width + x) * outChannels + oc] = sum;
      }
    }
  }
  return output;
};

const maxPool2 = (
  input: Float32Array,
  height: number,
  width: number,
  channels: number
): { data: Float32Array; height: number; width: number } => {
  const outHeight = height >> 1;
  const outWidth = width >> 1;
  const output = new Float32Array(outHeight * outWidth * channels);
  for (let y = 0; y < outHeight; y++) {
    for (let x = 0; x < outWidth; x++) {
      for (let c = 0; c < channels; c++) {
        let max = -Infinity;
        for (let dy = 0; dy < 2; dy++) {
          for (let dx = 0; dx < 2; dx++) {
            const value = input[((y * 2 + dy) * width + (x * 2 + dx)) * channels + c];
            if (value > max) max = value;
          }
        }
        output[(y * outWidth + x) * channels + c] = max;
      }
    }
  }
  return { data: output, height: outHeight, width: outWidth };
};

const dense = (
  input: Float32Array,
  weight: Float32Array,
  bias: Float32Array,
  outSize: number,
  applyRelu: boolean
): Float32Array => {
  const inSize = input.length;
  const output = new Float32Array(outSize);
  for (let j = 0; j < outSize; j++) {
    let sum = bias[j];
    for (let i = 0; i < inSize; i++) sum += input[i] * weight[i * outSize + j];
    if (applyRelu && sum < 0) sum = 0;
    output[j] = sum;
  }
  return output;
};

const softmax = (logits: Float32Array): Float32Array => {
  let max = -Infinity;
  for (let index = 0; index < logits.length; index++) {
    if (logits[index] > max) max = logits[index];
  }
  const output = new Float32Array(logits.length);
  let sum = 0;
  for (let index = 0; index < logits.length; index++) {
    const value = Math.exp(logits[index] - max);
    output[index] = value;
    sum += value;
  }
  for (let index = 0; index < output.length; index++) output[index] /= sum || 1;
  return output;
};

export const recognizeGlyph = (pixels: Float32Array | Uint8Array): CharRecognition => {
  if (pixels.length !== IMAGE_PIXELS) {
    throw new Error(`Expected ${IMAGE_PIXELS} glyph pixels, got ${pixels.length}`);
  }
  const model = getModel();
  const input = new Float32Array(IMAGE_PIXELS);
  for (let index = 0; index < IMAGE_PIXELS; index++) input[index] = pixels[index] > 0 ? 1 : 0;
  const conv1 = conv3x3(input, 32, 32, 1, model.conv1Weight, model.conv1Bias, CONV1, true);
  const pool1 = maxPool2(conv1, 32, 32, CONV1);
  const conv2 = conv3x3(pool1.data, pool1.height, pool1.width, CONV1, model.conv2Weight, model.conv2Bias, CONV2, true);
  const pool2 = maxPool2(conv2, pool1.height, pool1.width, CONV2);
  const conv3 = conv3x3(pool2.data, pool2.height, pool2.width, CONV2, model.conv3Weight, model.conv3Bias, CONV3, true);
  const pool3 = maxPool2(conv3, pool2.height, pool2.width, CONV3);
  const dense1 = dense(pool3.data, model.dense1Weight, model.dense1Bias, DENSE1, true);
  const logits = dense(dense1, model.dense2Weight, model.dense2Bias, CHAR_CLASSES.length, false);
  const probabilities = softmax(logits);
  let classId = 0;
  for (let index = 1; index < probabilities.length; index++) {
    if (probabilities[index] > probabilities[classId]) classId = index;
  }
  return {
    classId,
    char: CHAR_CLASSES[classId],
    confidence: probabilities[classId],
    probabilities,
  };
};

export const getTopClasses = (
  probabilities: Float32Array,
  count = 3
): CharTopClass[] =>
  Array.from(probabilities)
    .map((confidence, classId) => ({
      classId,
      char: CHAR_CLASSES[classId] ?? '',
      confidence,
    }))
    .filter((item) => item.char)
    .sort((a, b) => b.confidence - a.confidence)
    .slice(0, Math.max(0, count));

export const recognizeGlyphs = (glyphs: Glyph[]): GlyphSequenceRecognition => {
  const chars = glyphs.map((glyph) => recognizeGlyph(glyph.pixels));
  const text = chars.map((item) => item.char).join('');
  const confidence =
    chars.length > 0
      ? chars.reduce((sum, item) => sum + item.confidence, 0) / chars.length
      : 0;
  const minConfidence =
    chars.length > 0 ? chars.reduce((min, item) => Math.min(min, item.confidence), 1) : 0;
  return { text, confidence, minConfidence, chars };
};
