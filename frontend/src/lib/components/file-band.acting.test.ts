// SPDX-License-Identifier: AGPL-3.0-or-later
/* What the band under a picture draws, and taking the file out of each thing it belongs to: the
 * row goes on the press, with one write. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { libraryChanges } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import { FileBand, PANEL_WAIT_MS, type Membership } from './file-band.svelte';

const WROTE = {
	changed: 1,
	skipped: 0,
	reason: null,
	reason_many: null,
	vault_locked: false,
	decision_ids: ['d1'],
	faces: 0
};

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
		(band) => band.detach({ id: 'p1', name: 'Ada Byron' }),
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

describe('taking a person off the file', () => {
	const ADA = { id: 'p1', name: 'Ada Byron' };
	const FILE = { id: 'f1', name: 'pier.mp4' };

	/** The band with somebody either side of her, and what the server answers her removal. */
	async function pressed(answer: object): Promise<FileBand> {
		const three = [{ id: 'p0', name: 'Bo' }, ADA, { id: 'p2', name: 'Cy' }];
		let on = three;
		vi.mocked(api.get).mockImplementation((async (path: string) =>
			path === '/assets/f1/people' ? on : (LISTS[path] ?? [])) as never);
		vi.mocked(api.post).mockImplementation((async (path: string) => {
			sent.push([path, undefined]);
			if (path !== '/assets/people') {
				on = three;
				return { undone: true, said: null };
			}
			on = three.filter((one) => one.id !== 'p1');
			return { ...WROTE, only: FILE, ...answer };
		}) as never);
		const band = await drawn();
		await band.detach(ADA);
		return band;
	}

	const words = () =>
		(vi.mocked(toasts.show).mock.calls[0][0] as (string | { text: string })[])
			.map((one) => (typeof one === 'string' ? one : one.text))
			.join('');

	it('says so with an Undo that draws the chip in its own place', async () => {
		const rang = libraryChanges.generation;
		const band = await pressed({});
		expect(ids(band.people)).toEqual(['p0', 'p2']);
		expect(words()).toBe('pier.mp4 was removed from Ada Byron');
		// The faces under the picture read again on this bell.
		expect(libraryChanges.generation).toBe(rang + 1);

		vi.mocked(toasts.show).mock.calls[0][1]?.action?.run();

		await vi.waitFor(() => expect(ids(band.people)).toEqual(['p0', 'p1', 'p2']));
		expect(sent.at(-1)?.[0]).toBe('/workbench/decisions/d1/undo');
		expect(libraryChanges.generation).toBe(rang + 2);
	});

	it('says how many faces lost the name', async () => {
		await pressed({ faces: 2 });
		expect(words()).toBe(
			'pier.mp4 was removed from Ada Byron. The name was also cleared from 2 faces in the file.'
		);
	});

	it('cuts a long file name in its middle', async () => {
		await pressed({ only: { id: 'f1', name: `harbor-${'b'.repeat(60)}-end.mp4` } });
		expect(words()).toBe(`harbor-${'b'.repeat(14)}\u2026bb-end.mp4 was removed from Ada Byron`);
	});

	it('puts the chip back and offers no Undo when the server refuses', async () => {
		const band = await pressed({ changed: 0, skipped: 1, reason: 'No.', only: null });
		expect(ids(band.people)).toEqual(['p0', 'p1', 'p2']);
		expect(vi.mocked(toasts.show).mock.calls.every((call) => !call[1]?.action)).toBe(true);
	});
});

it('puts a Username back and says so when the server refuses', async () => {
	const band = await drawn();
	refuse = true;

	await band.unfile('u1');

	expect(band.filings.map((one) => one.username_id)).toEqual(['u1', 'u2']);
	expect(toasts.show).toHaveBeenCalledWith("Sift couldn't remove the username from this file", {
		tone: 'error',
		failure: expect.anything()
	});
});
