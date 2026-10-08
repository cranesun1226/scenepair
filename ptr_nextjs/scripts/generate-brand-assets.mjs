import sharp from "sharp";
import { mkdir, writeFile } from "node:fs/promises";
import { fileURLToPath } from "node:url";
import path from "node:path";

// Run with `pnpm generate:brand` from ptr_nextjs. This packages the approved
// SVG symbol and PNG wordmark masters into browser assets; edit masters, not outputs.
const root = fileURLToPath(new URL("../", import.meta.url));
const out = path.join(root, "public/brand");
const app = path.join(root, "src/app");
await mkdir(out, { recursive: true });
const wordmark = await sharp(path.join(root, "assets/brand/wordmark-source.png"))
  .trim()
  .png()
  .toBuffer();
// One vector silhouette is shared by color, ink, lime, and every app icon.
const colorSymbol = await sharp(path.join(root, "assets/brand/symbol-source.svg"), { density: 288 })
  .trim()
  .resize({ width: 2048 })
  .png()
  .toBuffer();
const symbol = await tint(colorSymbol, [23, 23, 23], 2048);
// Retain the established PNG master paths for consumers outside the web app.
await writeFile(path.join(root, "assets/brand/symbol-source.png"), colorSymbol);
await writeFile(path.join(root, "assets/brand/symbol-ink-source.png"), symbol);
const symbolColor = await sharp(colorSymbol).resize({ width: 512 }).png().toBuffer();
await sharp(wordmark).resize({ width: 960 }).png().toFile(path.join(out, "wordmark.png"));
await sharp(wordmark)
  .resize({ width: 640 })
  .webp({ lossless: true })
  .toFile(path.join(out, "wordmark.webp"));
await writeFile(path.join(out, "symbol-ink.png"), await tint(colorSymbol, [23, 23, 23], 512));
// Standard one-color/reversed derivatives keep the exact source alpha silhouette.
async function tint(input, rgb, width) {
  const { data, info } = await sharp(input)
    .resize({ width })
    .ensureAlpha()
    .raw()
    .toBuffer({ resolveWithObject: true });
  for (let i = 0; i < data.length; i += 4) {
    data[i] = rgb[0];
    data[i + 1] = rgb[1];
    data[i + 2] = rgb[2];
  }
  return sharp(data, { raw: info }).png().toBuffer();
}
await writeFile(path.join(out, "wordmark-reverse.png"), await tint(wordmark, [255, 255, 255], 960));
await writeFile(path.join(out, "symbol-lime.png"), await tint(colorSymbol, [212, 248, 132], 512));
await writeFile(path.join(out, "symbol-color.png"), symbolColor);
await writeFile(path.join(out, "symbol-transparent.png"), symbolColor);

async function circleIcon(
  size,
  { outerBackground = null, circleFraction = 0.92, markFraction = 0.64 } = {},
) {
  const diameter = Math.round(size * circleFraction);
  const circle = Buffer.from(
    `<svg width="${size}" height="${size}" viewBox="0 0 ${size} ${size}"><circle cx="${size / 2}" cy="${size / 2}" r="${diameter / 2}" fill="#ffffff" /></svg>`,
  );
  const mark = await sharp(colorSymbol)
    .resize({
      width: Math.round(size * markFraction),
      height: Math.round(size * markFraction),
      fit: "inside",
    })
    .png()
    .toBuffer();
  const background = outerBackground
    ? { width: size, height: size, channels: 3, background: outerBackground }
    : { width: size, height: size, channels: 4, background: { r: 0, g: 0, b: 0, alpha: 0 } };
  return sharp({ create: background })
    .composite([{ input: circle }, { input: mark, gravity: "centre" }])
    .png()
    .toBuffer();
}

async function maskableIcon(size) {
  const mark = await sharp(colorSymbol)
    .resize({ width: Math.round(size * 0.56), height: Math.round(size * 0.56), fit: "inside" })
    .png()
    .toBuffer();
  return sharp({ create: { width: size, height: size, channels: 3, background: "#ffffff" } })
    .composite([{ input: mark, gravity: "centre" }])
    .png()
    .toBuffer();
}

for (const size of [192, 512]) {
  const circle = await circleIcon(size);
  await writeFile(path.join(out, `icon-circle-${size}.png`), circle);
  // Keep the established public filenames as aliases for existing installs and bookmarks.
  await writeFile(path.join(out, `icon-${size}.png`), circle);
}
// Full-bleed white background plus the two-color mark inside the Android/Chrome OS safe area.
await writeFile(path.join(out, "icon-maskable-512.png"), await maskableIcon(512));
// Apple recommends an opaque icon; iOS/iPadOS applies the final circular or rounded mask.
await writeFile(
  path.join(app, "apple-icon.png"),
  await circleIcon(180, { outerBackground: "#ffffff", circleFraction: 0.88, markFraction: 0.6 }),
);
await writeFile(
  path.join(app, "icon.png"),
  await circleIcon(96, { circleFraction: 0.94, markFraction: 0.68 }),
);
// Stable current-brand URLs separate search discovery from cached legacy icon URLs.
await writeFile(path.join(out, "favicon-porturun.png"), await circleIcon(96));
await writeFile(path.join(out, "logo-porturun.png"), await circleIcon(512));
// Preserve the old public URL for bookmarks or consumers referencing it directly.
await writeFile(path.join(out, "porturun-logo.png"), await circleIcon(512));

const sizes = [16, 32, 48];
const frames = await Promise.all(
  sizes.map((size) => circleIcon(size, { circleFraction: 0.96, markFraction: 0.7 })),
);
const header = Buffer.alloc(6 + 16 * frames.length);
header.writeUInt16LE(1, 2);
header.writeUInt16LE(frames.length, 4);
let offset = header.length;
frames.forEach((frame, index) => {
  const start = 6 + index * 16;
  header[start] = sizes[index];
  header[start + 1] = sizes[index];
  header.writeUInt16LE(1, start + 4);
  header.writeUInt16LE(32, start + 6);
  header.writeUInt32LE(frame.length, start + 8);
  header.writeUInt32LE(offset, start + 12);
  offset += frame.length;
});
await writeFile(path.join(app, "favicon.ico"), Buffer.concat([header, ...frames]));

// A quiet, brand-only card; never contains a submitted URL or a receipt token.
const shareWordmark = await sharp(wordmark).resize({ width: 820 }).toBuffer();
await sharp({ create: { width: 1200, height: 630, channels: 3, background: "#ffffff" } })
  .composite([{ input: shareWordmark, gravity: "centre" }])
  .png()
  .toFile(path.join(out, "social-card.png"));
console.log("Brand assets generated from SVG symbol and PNG wordmark masters.");
