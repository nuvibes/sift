// SPDX-License-Identifier: AGPL-3.0-or-later
/* What `check_one_size.js` finds, and what it leaves alone. */
import { expect, it } from 'vitest';
import { sizesDivided } from '../../../scripts/check_one_size.js';

it.each([
	'const mb = value / (1024 * 1024);',
	'`${(bytes / 1024 / 1024).toFixed(1)} MB`',
	'`${(bytes / 1_000_000_000).toFixed(1)} GB`',
	'const mb = bytes / 1e6;',
	'const gb = bytes / (1024 ** 3);',
	'const mb = bytes / 1048576;'
])('finds a size worked out by hand: %s', (written) => {
	expect(sizesDivided(written)).toBe(1);
});

it.each([
	'const most = 64 * 1024 * 1024;',
	'if (bytes > 1_000_000) return;',
	'const at = Math.round(seconds * 1e6) / 1e5;',
	'/* the old way: bytes / 1e6 */'
])('leaves a limit, a threshold and a comment alone: %s', (written) => {
	expect(sizesDivided(written)).toBe(0);
});
