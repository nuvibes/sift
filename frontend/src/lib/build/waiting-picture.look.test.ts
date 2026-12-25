/* A picture waiting its turn has no address yet, and a browser draws an outline round one. */

import { readFileSync } from 'node:fs';
import { dirname, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { expect, it } from 'vitest';

import { withoutComments } from '../../../scripts/lib/tree.js';

const SHEET = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', 'app.css');

it('draws nothing for an image that has no address yet', () => {
	const css = withoutComments(readFileSync(SHEET, 'utf8'));
	expect(css).toMatch(/img:not\(\[src\]\)\s*\{\s*visibility:\s*hidden;\s*\}/);
});
