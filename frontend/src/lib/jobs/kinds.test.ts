import { describe, expect, it } from 'vitest';
import type { JobsPage } from './family';
import { kindChoices } from './kinds';
import { OLDER_KINDS } from './queue.svelte';

/* The list's Type choice: the kinds the server names, by their names, and ONE "Runs from older versions" for
 * every kind this version no longer runs, whose stored id is never a word on the list. */

function page(over: Partial<JobsPage>): JobsPage {
	return {
		jobs: [],
		total: 0,
		counts: {},
		tallies: {},
		by_type: {},
		names: {},
		older: [],
		work: {},
		families: {},
		housekeeping: [],
		checking_database: false,
		stepping_back: false,
		step_back_share: 25,
		step_back_for: null,
		step_back_over: [],
		turbo_mode: false,
		importing: { files: 0, asset_id: null, name: null },
		runs: null,
		failed_task: null,
		paused: false,
		...over
	};
}

const HELD = page({
	names: {
		fingerprint_stash_box: 'Fingerprinting for duplicates',
		thumbnail: 'Generating thumbnail'
	},
	older: ['face_asked_only', 'download_undouble_names'],
	by_type: {
		thumbnail: { done: 4 },
		face_asked_only: { done: 2, failed: 1 },
		download_undouble_names: { done: 3 }
	}
});

describe('the Type choice', () => {
	it('offers every named kind by its name, then one choice for the older kinds', () => {
		expect(kindChoices(HELD, null, 'Runs from older versions')).toEqual([
			{ value: 'fingerprint_stash_box', label: 'Fingerprinting for duplicates' },
			{ value: 'thumbnail', label: 'Generating thumbnail' },
			{ value: OLDER_KINDS, label: 'Runs from older versions' }
		]);
	});

	it('never offers a stored id as a word', () => {
		const words = kindChoices(HELD, 'face_asked_only', 'Runs from older versions').map(
			(one) => one.label
		);
		expect(words).not.toContain('face_asked_only');
		expect(words).not.toContain('download_undouble_names');
	});

	it('offers no older choice while the table holds none, unless it is the one chosen', () => {
		const none = page({ names: { thumbnail: 'Generating thumbnail' } });
		expect(kindChoices(none, null, 'Runs from older versions').map((one) => one.value)).toEqual([
			'thumbnail'
		]);
		expect(kindChoices(none, OLDER_KINDS, 'Runs from older versions').at(-1)?.value).toBe(
			OLDER_KINDS
		);
	});

	it('keeps a chosen kind whose last row went, under the name it was given', () => {
		const gone = page({ names: {} });
		expect(
			kindChoices(gone, 'thumbnail', 'Runs from older versions', {
				thumbnail: 'Generating thumbnail'
			})
		).toEqual([{ value: 'thumbnail', label: 'Generating thumbnail' }]);
	});
});
