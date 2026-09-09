import sharp from 'sharp';
import { mkdir, writeFile } from 'node:fs/promises';
import { fileURLToPath } from 'node:url';
import path from 'node:path';

// Packaging only: preserve the approved artwork; trim transparent clear space,
// resize, and export the formats consumed by browsers and the shared UI.
const root = fileURLToPath(new URL('../', import.meta.url));
const out = path.join(root, 'public/brand');
const app = path.join(root, 'src/app');
await mkdir(out, { recursive: true });
const lockup = await sharp(path.join(root, 'assets/brand/lockup-source.png')).trim().png().toBuffer();
const symbol = await sharp(path.join(root, 'assets/brand/symbol-ink-source.png')).trim().png().toBuffer();
const colorSymbol = await sharp(path.join(root, 'assets/brand/symbol-source.png')).trim().png().toBuffer();
await sharp(lockup).resize({ width: 960 }).png().toFile(path.join(out, 'logo-color.png'));
await sharp(lockup).resize({ width: 640 }).webp({ lossless: true }).toFile(path.join(out, 'logo-color.webp'));
await sharp(symbol).resize({ width: 512 }).png().toFile(path.join(out, 'symbol-ink.png'));
// Standard one-color/reversed derivatives keep the exact source alpha silhouette.
async function tint(input, rgb, width) {
  const { data, info } = await sharp(input).resize({ width }).ensureAlpha().raw().toBuffer({ resolveWithObject: true });
  for (let i = 0; i < data.length; i += 4) { data[i] = rgb[0]; data[i + 1] = rgb[1]; data[i + 2] = rgb[2]; }
  return sharp(data, { raw: info }).png().toBuffer();
}
const mono = await tint(lockup, [25, 35, 29], 960);
await writeFile(path.join(out, 'logo-ink.png'), mono);
await sharp(mono).resize({ width: 640 }).webp({ lossless: true }).toFile(path.join(out, 'logo-ink.webp'));
await writeFile(path.join(out, 'logo-reverse.png'), await tint(lockup, [255, 255, 255], 960));
await writeFile(path.join(out, 'symbol-lime.png'), await tint(symbol, [212, 248, 132], 512));
await sharp(colorSymbol).resize({ width: 512 }).png().toFile(path.join(out, 'symbol-color.png'));


async function icon(size, fraction = .72) {
  const mark = await sharp(colorSymbol).resize({ width: Math.round(size * fraction), height: Math.round(size * fraction), fit: 'inside' }).toBuffer();
  return sharp({ create: { width: size, height: size, channels: 3, background: '#ffffff' } })
    .composite([{ input: mark, gravity: 'centre' }]).png().toBuffer();
}
for (const size of [192, 512]) await writeFile(path.join(out, `icon-${size}.png`), await icon(size));
// All artwork fits inside the central 80%-diameter safe circle even under OS masks.
await writeFile(path.join(out, 'icon-maskable-512.png'), await icon(512, .60));
await writeFile(path.join(app, 'apple-icon.png'), await icon(180, .68));
await writeFile(path.join(app, 'icon.png'), await icon(48, .80));
// Preserve the old public URL for bookmarks or consumers referencing it directly.
await writeFile(path.join(out, 'porturun-logo.png'), await icon(512));

const sizes = [16, 32, 48];
const frames = await Promise.all(sizes.map(size => icon(size, .84)));
const header = Buffer.alloc(6 + 16 * frames.length);
header.writeUInt16LE(1, 2);
header.writeUInt16LE(frames.length, 4);
let offset = header.length;
frames.forEach((frame, index) => {
  const start = 6 + index * 16;
  header[start] = sizes[index]; header[start + 1] = sizes[index];
  header.writeUInt16LE(1, start + 4); header.writeUInt16LE(32, start + 6);
  header.writeUInt32LE(frame.length, start + 8); header.writeUInt32LE(offset, start + 12);
  offset += frame.length;
});
await writeFile(path.join(app, 'favicon.ico'), Buffer.concat([header, ...frames]));

// A quiet, brand-only card; never contains a submitted URL or a receipt token.
const shareLogo = await sharp(lockup).resize({ width: 820 }).toBuffer();
await sharp({ create: { width: 1200, height: 630, channels: 3, background: '#ffffff' } })
  .composite([{ input: shareLogo, gravity: 'centre' }]).png().toFile(path.join(out, 'social-card.png'));
console.log('Brand assets generated from approved PNG masters.');
