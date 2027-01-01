import { readFileSync } from 'node:fs';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { GRID_GUTTER } from './justify';

const APP_CSS = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', 'app.css');

describe('the gutter is one number', () => {
	it('the stylesheet declares what the layout subtracts', () => {
		const declared = readFileSync(APP_CSS, 'utf8').match(/--grid-gutter:\s*(\d+)px/);

		expect(declared, '`--grid-gutter` is not declared in app.css, or not in pixels').not.toBeNull();
		expect(
			Number(declared?.[1]),
			'the stylesheet and `GRID_GUTTER` in lib/grid/justify.ts disagree. Every row is scaled to\n' +
				'span the container exactly, with the gutter subtracted per gap, so a wider gap in the\n' +
				'stylesheet than the maths allowed for overflows every row by the difference times the\n' +
				'number of gaps in it.'
		).toBe(GRID_GUTTER);
	});
});
