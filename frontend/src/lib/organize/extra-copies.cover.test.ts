// SPDX-License-Identifier: AGPL-3.0-or-later
/* What the last pass over extra copies says it did, and the count, the list and the setting the
   panel reads and writes. */
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import { formatBytes } from '$lib/settings-ui/maintenance-state.svelte';
import {
	ExtraCopies,
	lastPassSaid,
	stayedFor,
	type ExtraCopiesCount,
	type ExtraCopiesView
} from './extra-copies.svelte';

const get = vi.spyOn(api, 'get');
const post = vi.spyOn(api, 'post');

type Last = NonNullable<ExtraCopiesView['last']>;

function view(more: Partial<ExtraCopiesView> = {}): ExtraCopiesView {
	return { choices: [], last: null, left: [], left_total: 0, mode: 'off', ...more };
}

const last = (more: Partial<Last>): ExtraCopiesView =>
	view({
		last: { ended_at: 1, files: 0, freed_bytes: 0, left: [], mode: 'sift', removed: 0, ...more }
	});

const copy = (id: string) => ({
	asset_id: id,
	location_id: `l-${id}`,
	path: null,
	reason: 'in_use'
});

const page = (more: Partial<ExtraCopiesCount>): ExtraCopiesCount => ({
	copies: 0,
	files: 0,
	size_bytes: 0,
	after: null,
	...more
});

beforeEach(() => {
	get.mockReset();
	post.mockReset().mockResolvedValue({});
});

describe('what the last pass did', () => {
	it('is not said before there has been one', () => {
		expect(lastPassSaid(view())).toBe('');
	});

	it('is said by where the copies went, with what it freed only from the disk', () => {
		expect(lastPassSaid(last({ mode: 'sift', removed: 3, files: 2, freed_bytes: 5000 }))).toBe(
			'The last task removed 3 copies of 2 files from Sift.'
		);
		expect(lastPassSaid(last({ mode: 'disk', removed: 1, files: 1, freed_bytes: 5000 }))).toBe(
			`The last task deleted 1 copy of 1 file from your disk, freeing ${formatBytes(5000)}.`
		);
	});

	it('gives each reason a copy stayed after its count', () => {
		const left = [
			{ reason: 'read_only', count: 2 },
			{ reason: 'in_use', count: 1 }
		];
		expect(lastPassSaid(last({ left }))).toBe(
			"The last task removed no copies, and 3 copies stayed: 2 in a folder Sift can't change, 1 open in another program."
		);
	});

	it('still says something of a reason it has never heard of', () => {
		expect(stayedFor('something_new')).toBe('left for another reason');
	});
});

describe('the list of copies that stayed', () => {
	it('is read on as far as a press asks, and as far again when the library changes', async () => {
		const copies = new ExtraCopies();
		get.mockResolvedValueOnce(view({ mode: 'sift', left: [copy('a'), copy('b')], left_total: 3 }));
		await copies.load();
		const many = Array.from({ length: 30 }, (_, at) => copy(`c${at}`));
		get.mockResolvedValue(view({ mode: 'sift', left: many, left_total: 40 }));
		await copies.more(30);
		await copies.load();
		const asked = { query: { offset: 0, limit: 30 } };
		expect(get.mock.calls.slice(1)).toEqual([
			['/reclaim/automatic', asked],
			['/reclaim/automatic', asked]
		]);
		expect(copies.left).toHaveLength(30);
		expect(copies.view?.mode).toBe('sift');
	});

	it('keeps what it holds when the next page fails, and says so', async () => {
		const copies = new ExtraCopies();
		get.mockResolvedValueOnce(view({ left: [copy('a')] }));
		await copies.load();
		get.mockRejectedValueOnce(new Error('down'));
		await copies.more(5);
		expect(copies.left).toHaveLength(1);
		expect(copies.problem).toBe("The list of copies that stayed couldn't be loaded.");
	});

	it('says the panel could not be read until a read lands', async () => {
		const copies = new ExtraCopies();
		get.mockRejectedValueOnce(new Error('down'));
		await copies.load();
		expect(copies.problem).toBe("Removing extra copies couldn't be loaded.");
		expect(copies.view).toBeNull();
		get.mockResolvedValueOnce(view());
		await copies.load();
		expect(copies.problem).toBeUndefined();
	});
});

describe('counting before it is turned on', () => {
	it('adds up every page, each asked from where the last one ended', async () => {
		get
			.mockResolvedValueOnce(page({ copies: 2, files: 1, size_bytes: 10, after: 'k1' }))
			.mockResolvedValueOnce(page({ copies: 3, files: 2, size_bytes: 5 }));
		const copies = new ExtraCopies();
		const counting = copies.count();
		expect(copies.busy).toBe(true);
		expect(await counting).toEqual({ copies: 5, files: 3, size_bytes: 15, after: null });
		expect(copies.busy).toBe(false);
		expect(get.mock.calls).toEqual([
			['/reclaim/automatic/count', { query: { after: '' } }],
			['/reclaim/automatic/count', { query: { after: 'k1' } }]
		]);
	});

	it('answers nothing rather than a part when a page fails', async () => {
		get
			.mockResolvedValueOnce(page({ copies: 2, files: 1, after: 'k1' }))
			.mockRejectedValueOnce(new Error('down'));
		const copies = new ExtraCopies();
		expect(await copies.count()).toBeNull();
		expect(copies.problem).toBe("Sift couldn't count the extra copies.");
		expect(copies.busy).toBe(false);
	});
});

describe('choosing the setting', () => {
	it('writes it down and reads the panel again', async () => {
		get.mockResolvedValue(view({ mode: 'disk' }));
		const copies = new ExtraCopies();
		expect(await copies.choose('disk')).toBe(true);
		expect(post).toHaveBeenCalledExactlyOnceWith('/reclaim/automatic', { body: { mode: 'disk' } });
		expect(copies.view?.mode).toBe('disk');
		expect(copies.busy).toBe(false);
	});

	for (const [failure, said] of [
		[new ApiError(409, 'refused', 'Another task is running.'), 'Another task is running.'],
		[new Error('down'), "That setting couldn't be changed. Try again."]
	] as const) {
		it(`says "${said}" when it is refused, and leaves the setting as it was`, async () => {
			post.mockRejectedValue(failure);
			const copies = new ExtraCopies();
			expect(await copies.choose('disk')).toBe(false);
			expect(copies.problem).toBe(said);
			expect(get).not.toHaveBeenCalled();
			expect(copies.busy).toBe(false);
		});
	}
});
