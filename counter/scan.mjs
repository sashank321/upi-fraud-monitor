import jsQR from "jsqr";

function draw(source, [x, y, width, height], limit) {
  const scale = Math.min(1, limit / Math.max(width, height));
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(width * scale));
  canvas.height = Math.max(1, Math.round(height * scale));
  const context = canvas.getContext("2d", { willReadFrequently: true });
  context.drawImage(source, x, y, width, height, 0, 0, canvas.width, canvas.height);
  return { canvas, context };
}

/* Compare each point with its close surroundings. This recovers codes under a strong shine. */
function evenOut({ data, width, height }) {
  const row = width + 1;
  const sums = new Float64Array(row * (height + 1));
  const light = new Float32Array(width * height);
  for (let y = 0; y < height; y += 1) for (let x = 0; x < width; x += 1) {
    const at = y * width + x;
    light[at] = (data[at * 4] + 2 * data[at * 4 + 1] + data[at * 4 + 2]) / 4;
    sums[(y + 1) * row + x + 1] = light[at] + sums[y * row + x + 1] + sums[(y + 1) * row + x] - sums[y * row + x];
  }
  const reach = Math.round(Math.max(width, height) * .03);
  for (let y = 0; y < height; y += 1) for (let x = 0; x < width; x += 1) {
    const [left, right, top, bottom] = [Math.max(0, x - reach), Math.min(width, x + reach + 1), Math.max(0, y - reach), Math.min(height, y + reach + 1)];
    const mean = (sums[bottom * row + right] - sums[top * row + right] - sums[bottom * row + left] + sums[top * row + left]) / ((right - left) * (bottom - top));
    const at = (y * width + x) * 4;
    data[at] = data[at + 1] = data[at + 2] = light[y * width + x] > mean ? 255 : 0;
  }
}

function readArea(source, area, { limit, even }, found) {
  const { canvas, context } = draw(source, area, limit);
  // After reading one code, cover it and look again.
  for (let round = 0; round < 3; round += 1) {
    const image = context.getImageData(0, 0, canvas.width, canvas.height);
    if (even) evenOut(image);
    const code = jsQR(image.data, image.width, image.height);
    if (!code) return;
    if (code.data) found.add(code.data);
    const corner = code.location;
    context.fillStyle = "#808080";
    context.beginPath();
    for (const point of [corner.topLeftCorner, corner.topRightCorner, corner.bottomRightCorner, corner.bottomLeftCorner]) context.lineTo(point.x, point.y);
    context.fill();
  }
}

/* Two codes side by side confuse the reader, so also search overlapping parts of the picture. */
function readAll(source, width, height, way) {
  const found = new Set();
  const part = .6;
  for (const [x, y, w, h] of [[0, 0, 1, 1], [0, 0, part, 1], [1 - part, 0, part, 1], [0, 0, 1, part], [0, 1 - part, 1, part]]) {
    readArea(source, [x * width, y * height, w * width, h * height], way, found);
  }
  return [...found];
}

export const WAYS = [{ limit: 700 }, { limit: 1000 }, { limit: 1400 }, { limit: 700, even: true }];

let native;
async function detector() {
  if (native === undefined) {
    try { native = (await window.BarcodeDetector?.getSupportedFormats())?.includes("qr_code") ? new window.BarcodeDetector({ formats: ["qr_code"] }) : null; }
    catch { native = null; }
  }
  return native;
}

/* Never stop at the first good code, because a fake may sit beside it. Video tries one way per frame
   to stay quick on a cheap phone, and the caller combines the frames. A photo tries them all. */
export async function findCodes(source, width, height, frame) {
  const reader = await detector();
  if (reader) {
    try {
      const codes = (await reader.detect(source)).map((item) => item.rawValue).filter(Boolean);
      if (codes.length) return [...new Set(codes)];
    } catch { /* The built-in reader can fail on some phones. Use the bundled one. */ }
  }
  const found = new Set();
  for (const way of frame === undefined ? WAYS : [WAYS[frame % WAYS.length]]) {
    for (const code of readAll(source, width, height, way)) found.add(code);
  }
  return [...found];
}
