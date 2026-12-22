// SPDX-License-Identifier: AGPL-3.0-or-later
/* What the band under a picture draws, and taking the file out of each thing it belongs to: the
 * row goes on the press, with one write. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { FileBand, PANEL_WAIT_MS, type Membership } from './file-band.svelte';

const WROTE = { changed: 1, skipped: 0, reason: null, reason_many: null, vault_locked: false };

const LISTS: Record<string, unknown> = {
	'/assets/f1/people': [{ id: 'p1', name: 'Ada Byron' }],
	'/assets/f1/filings': [
		{ username_id: 'u1', username: 'ada', site_id: 's1', site: 'Another Studio' },
		{ username_id: 'u2', username: 'ada2', site_id: null, site: null }
	],
	'/assets/f1/tags': [{ id: 't1', name: 'beach' }],
	'/collections': { items: [{ id: 'c1', name: 'Summer' }], total: 1, offset: 0 },
	'/photo-sets': { items: [{ id: 'h1', name: 'Pier' }], total: 1, offset: 0 },
	'/songs': { items: [{ id: 'g1', name: 'Harbor lights' }], total: 1, offset: 0 }
};

let refuse: boolean;
let sent: [string, unknown][];

function write(path: string, options?: { body?: unknown; query?: unknown }) {
	sent.push([path, options?.body]);
	return refuse ? Promise.reject(new Error('no')) : Promise.resolve(WROTE);
}

beforeEach(() => {
	refuse = false;
	sent = [];
	vi.spyOn(api, 'get').mockImplementation((async (path: string) => LISTS[path] ?? []) as never);
	vi.spyOn(api, 'post').mockImplementation(write as never);
	vi.spyOn(api, 'del').mockImplementation(write as never);
	vi.spyOn(toasts, 'show').mockReturnValue(0 as never);
});

afterEach(() => {
	vi.useRealTimers();
	vi.restoreAllMocks();
});

async function drawn(): Promise<FileBand> {
	const band = new FileBand(() => 'f1');
	await band.load('f1');
	return band;
}

const ids = (rows: readonly { id: string }[]) => rows.map((one) => one.id);

describe('what a file belongs to', () => {
	it('is drawn by kind, each asked for this file', async () => {
		const band = await drawn();

		expect(ids(band.people)).toEqual(['p1']);
		expect(ids(band.heldBy)).toEqual(['c1']);
		expect(ids(band.shotIn)).toEqual(['h1']);
		expect(ids(band.setTo)).toEqual(['g1']);
		expect(ids(band.tags)).toEqual(['t1']);
		expect(api.get).toHaveBeenCalledWith('/collections', { query: { asset: 'f1', limit: 50 } });
	});

	it('names the one Site a song could have come from, and none where two could have', async () => {
		const band = await drawn();
		expect(band.onlySite).toBe('Another Studio');
		band.filings = [...band.filings, { ...band.filings[0], site_id: 's2', site: 'Harbor' }];
		expect(band.onlySite).toBeNull();
	});

	it('keeps what is drawn when one list cannot be read, and still reads the rest', async () => {
		const band = await drawn();
		vi.mocked(api.get).mockImplementation((async (path: string) => {
			if (path === '/assets/f1/tags') return [{ id: 't2', name: 'dusk' }];
			throw new Error('no');
		}) as never);

		await band.load('f1');

		expect(ids(band.people)).toEqual(['p1']);
		expect(band.filings).toHaveLength(2);
		expect(ids(band.tags)).toEqual(['t2']);
		expect(band.bandFor).toBe('f1');
	});

	it('reads the lists anyway when no picture ever says it is up', () => {
		vi.useFakeTimers();
		const band = new FileBand(() => 'f1');
		band.step();
		vi.advanceTimersByTime(PANEL_WAIT_MS - 1);
		expect(api.get).not.toHaveBeenCalled();
		vi.advanceTimersByTime(1);
		expect(band.settled).toBe('f1');
		expect(api.get).toHaveBeenCalledWith('/assets/f1/people');
	});
});

const row = (kind: Membership['kind'], id: string) => ({ kind, id, name: id }) as Membership;

/* Each cross on the band: the press, what is left of its list, and the write it sends first. */
const CROSSES: [
	string,
	(band: FileBand) => Promise<void>,
	(band: FileBand) => number,
	string,
	unknown
][] = [
	[
		'a collection',
		(band) => band.leave(row('collection', 'c1')),
		(band) => band.heldBy.length,
		'/collections/c1/items',
		{ asset_ids: ['f1'], action: 'remove' }
	],
	[
		'a song',
		(band) => band.leave(row('song', 'g1')),
		(band) => band.setTo.length,
		'/songs/g1/files',
		{ asset_ids: ['f1'] }
	],
	[
		'a tag',
		(band) => band.untag('t1'),
		(band) => band.tags.length,
		'/assets/tags',
		{ asset_ids: ['f1'], tag_ids: ['t1'], add: false }
	],
	[
		'a photo set',
		(band) => band.leave(row('photo_set', 'h1')),
		(band) => band.shotIn.length,
		'/photo-sets/h1/items',
		{ asset_ids: ['f1'] }
	],
	[
		'a Username',
		(band) => band.unfile('u1'),
		(band) => band.filings.length - 1,
		'/assets/f1/filings/u1',
		undefined
	],
	[
		'a person',
		(band) => band.detach('p1'),
		(band) => band.people.length,
		'/assets/people',
		{ asset_ids: ['f1'], person_ids: ['p1'], add: false }
	]
];

describe.each(CROSSES)('taking the file off %s', (_name, press, left, path, body) => {
	it('drops the row on the press and sends one write', async () => {
		const band = await drawn();
		expect(left(band)).toBe(1);

		const pressing = press(band);
		expect(left(band)).toBe(0);
		await pressing;

		expect(sent).toEqual([[path, body]]);
		expect(left(band)).toBe(0);
	});
});

it('puts a Username back and says so when the server refuses', async () => {
	const band = await drawn();
	refuse = true;

	await band.unfile('u1');

	expect(band.filings.map((one) => one.username_id)).toEqual(['u1', 'u2']);
	expect(toasts.show).toHaveBeenCalledWith("Sift couldn't remove the username from this file", {
		tone: 'error'
	});
});
