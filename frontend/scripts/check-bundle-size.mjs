// M10 bundle size budget check — ensures production JS stays lean.
import fs from 'node:fs';
import path from 'node:path';
import zlib from 'node:zlib';

const MAX_RAW_KB = 1000;
const MAX_GZIP_KB = 320;
const assetsDir = path.resolve(process.cwd(), 'dist', 'assets');

if (!fs.existsSync(assetsDir)) {
  console.error('dist/assets not found. Run `npm run build` first.');
  process.exit(1);
}

let totalRaw = 0;
let totalGzip = 0;
for (const file of fs.readdirSync(assetsDir)) {
  if (!file.endsWith('.js')) continue;
  const buf = fs.readFileSync(path.join(assetsDir, file));
  totalRaw += buf.length;
  totalGzip += zlib.gzipSync(buf).length;
}

const rawKb = (totalRaw / 1024).toFixed(1);
const gzipKb = (totalGzip / 1024).toFixed(1);
console.log(`JS bundle: ${rawKb} KB raw (limit ${MAX_RAW_KB} KB) | ${gzipKb} KB gzip (limit ${MAX_GZIP_KB} KB)`);

if (totalRaw > MAX_RAW_KB * 1024 || totalGzip > MAX_GZIP_KB * 1024) {
  console.error('Bundle exceeded size budget!');
  process.exit(1);
}
console.log('Bundle size check passed.');
