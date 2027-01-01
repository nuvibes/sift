import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { expect, it } from 'vitest';

const here = dirname(fileURLToPath(import.meta.url));
const source = readFileSync(join(here, 'CellMenu.svelte'), 'utf8')
	.replace(/<!--[\s\S]*?-->/g, '')
	.replace(/\/\*[\s\S]*?\*\//g, '');

it('takes its save row from the shared verbs', () => {
	expect(source).toMatch(/all\.find\(\(one\) => one\.id === 'save'\)/);
	expect(source).toMatch(/<VerbMenuItems verbs=\{\[save\]\}/);
});

it('writes no save row of its own', () => {
	expect(source, 'a hand-written save row is back beside the shared one').not.toMatch(
		/label="Save[^"]*"/
	);
	expect(source).not.toMatch(/saveToDevice/);
});

it('dims adding and duplicating once the wall is at the largest layout', () => {
	expect(source).toMatch(/label="Add a cell"[^>]*disabled=\{!wall\.canGrow\}/);
	expect(source).toMatch(/label="Duplicate cell"[^>]*disabled=\{!wall\.canGrow\}/);
});
