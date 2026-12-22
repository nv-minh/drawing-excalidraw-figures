#!/usr/bin/env node
/** Build-time browser bundles for `scripts/ve.py` and `engine/excalidraw.py`.
 *
 *  Produces two minified ESM bundles in `.cache/`:
 *    - `.cache/ve.bundle.js`   slim bundle for `ve.py`: only what draws and exports a scene
 *    - `.cache/exca.bundle.js` full bundle for `engine/excalidraw.py` (includes __m2e)
 *
 *  Re-run after `npm install` (`npm run bundle`). `_ensure_bundle()` invokes it automatically.
 */
import { build } from 'esbuild';
import path from 'node:path';
import { mkdirSync, rmSync, statSync } from 'node:fs';

const root = path.join(import.meta.dirname, '..');
const cache = path.join(root, '.cache');
mkdirSync(cache, { recursive: true });
rmSync(path.join(cache, 'exca-entry.js'), { force: true });

const common = {
  bundle: true,
  minify: true,
  format: 'esm',
  target: 'es2022',
  define: { 'process.env.NODE_ENV': '"production"' },
  loader: { '.woff2': 'dataurl', '.ttf': 'dataurl', '.png': 'dataurl', '.svg': 'dataurl' },
  logLevel: 'error',
};

// What the editor loads on demand (mermaid, interface languages, font subsetting) is never reached from `ve.py`.
const leaveOutLazyParts = {
  name: 'leave-out-lazy-parts',
  setup(b) {
    b.onResolve({ filter: /.*/ }, (a) => (a.kind === 'dynamic-import' ? { path: a.path, external: true } : undefined));
  },
};

const veOut = path.join(cache, 've.bundle.js');
const fullOut = path.join(cache, 'exca.bundle.js');

await Promise.all([
  build({
    ...common,
    stdin: {
      resolveDir: root,
      contents: `
import { exportToSvg, convertToExcalidrawElements, FONT_FAMILY } from '@excalidraw/excalidraw';
Object.assign(window, {
  __toSvg: exportToSvg,
  __conv: convertToExcalidrawElements,
  __FF: FONT_FAMILY,
  __ready: true,
});
`,
    },
    plugins: [leaveOutLazyParts],
    outfile: veOut,
  }),
  build({
    ...common,
    stdin: {
      resolveDir: root,
      contents: `
import { parseMermaidToExcalidraw } from '@excalidraw/mermaid-to-excalidraw';
import { exportToSvg, convertToExcalidrawElements, FONT_FAMILY } from '@excalidraw/excalidraw';
Object.assign(window, {
  __m2e: parseMermaidToExcalidraw,
  __toSvg: exportToSvg,
  __conv: convertToExcalidrawElements,
  __FF: FONT_FAMILY,
  __ready: true,
});
`,
    },
    outfile: fullOut,
  }),
]);

const mb = (p) => `${(statSync(p).size / (1024 * 1024)).toFixed(2)} MB`;
console.log(`✓ .cache/ve.bundle.js (${mb(veOut)})`);
console.log(`✓ .cache/exca.bundle.js (${mb(fullOut)})`);
