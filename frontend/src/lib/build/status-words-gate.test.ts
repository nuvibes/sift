// SPDX-License-Identifier: AGPL-3.0-or-later
/* `check_status_words.js`: a retired status word is refused wherever a screen says a state, and a
   decided word, a reason in its place and a sentence that only mentions one pass. */

import { describe, expect, it } from 'vitest';

import { retiredStatusIn, statusWords } from '../../../scripts/lib/status-words.js';
import { LABELS } from '$lib/components/common/Badge.svelte';

const AT = 'lib/jobs/family.ts';

describe('the status-word gate', () => {
	it.each([
		['Landed', 'Done'],
		['Sent', 'Done'],
		['Active', 'In progress'],
		['Not started', 'Queued'],
		['Already here', 'Already in library'],
		['48 waiting, runs as files are imported', 'Queued'],
		['3 files waiting', 'Queued'],
		['1 left out', 'Failed'],
		['Left out: Thumbnails', 'Failed'],
		['Running now', 'In progress'],
		['Nothing waiting.', 'Up to date']
	])('refuses "%s", and says %s instead', (text, instead) => {
		expect(retiredStatusIn(text, AT)?.instead).toBe(instead);
	});

	it.each([
		'Queued',
		'48 queued \u2014 runs as files are imported',
		'3 files failed',
		'Up to date',
		'Waiting for quiet hours',
		'Waiting for cookies',
		'Already in library',
		'Sent to the other device on Tuesday.',
		'sent'
	])('passes "%s"', (text) => {
		expect(retiredStatusIn(text, AT)).toBeNull();
	});

	it('leaves the player its own Stopped, and nowhere else', () => {
		expect(retiredStatusIn('Stopped', 'lib/theater/echoes.ts')).toBeNull();
		expect(retiredStatusIn('Stopped', AT)?.instead).toBe('Canceled');
	});

	it('passes a string listed as no state, in its own file only', () => {
		expect(retiredStatusIn('Sent', 'lib/settings-ui/Swaps.search.ts')).toBeNull();
		expect(retiredStatusIn('Sent', 'lib/settings-ui/Other.search.ts')).not.toBeNull();
	});

	it("holds the decided list to the Badge's own words, Up to date beside them", () => {
		expect(statusWords().decided).toEqual([...Object.values(LABELS), 'Up to date']);
	});
});
