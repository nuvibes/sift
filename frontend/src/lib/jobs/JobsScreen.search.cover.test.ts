// SPDX-License-Identifier: AGPL-3.0-or-later
/* Why a task failed, on the hover of what says so. */
import { expect, it } from 'vitest';
import { COPY } from './JobsScreen.search';

it('ends the reason with one full stop, whether or not it came with one', () => {
	const said = 'The drive is full. Press to see this run among the failed runs.';
	expect(COPY.failedWhy('The drive is full.')).toBe(said);
	expect(COPY.failedWhy('The drive is full')).toBe(said);
});

it('leaves a full stop inside the reason alone', () => {
	expect(COPY.failedWhy('Version 1.2 could not be read')).toBe(
		'Version 1.2 could not be read. Press to see this run among the failed runs.'
	);
});
