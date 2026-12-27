// SPDX-License-Identifier: AGPL-3.0-or-later
/* Enrichment as a menu asks about it: Kept local, the stash-boxes and the song lookup offered,
 * and where each row of a wall stands. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { libraryChanges } from '$lib/library/changes.svelte';
import { toasts } from '$lib/shell/toasts.svelte';
import type { EnrichmentState } from '$lib/entity/enrichment.svelte';

type Module = typeof import('$lib/entity/enrichment.svelte');

const state = (id: string, over: Partial<EnrichmentState> = {}): EnrichmentState => ({
	subject: 'person',
	id,
	kept_local: false,
	refused: false,
	why: '',
	runs: [],
	...over
});

const settled = async () => {
	for (let turn = 0; turn < 4; turn += 1) await Promise.resolve();
	flushSync();
};

let said: ReturnType<typeof vi.spyOn>;
let enrichment: Module;

beforeEach(async () => {
	vi.spyOn(api, 'get');
	vi.spyOn(api, 'put');
	said = vi.spyOn(toasts, 'show').mockReturnValue(0 as never);
	enrichment = await import('$lib/entity/enrichment.svelte');
	enrichment.forgetEnrichBoxes();
});

afterEach(() => {
	vi.restoreAllMocks();
});

describe('Kept local', () => {
	it.each([
		[true, 'Kept local, so Sift sends nothing about this person outside the computer running Sift'],
		[false, 'You can enrich this person from a stash-box again']
	])('sends %s and says what changed', async (kept, words) => {
		vi.mocked(api.put).mockResolvedValue(state('p1', { kept_local: kept }) as never);

		expect((await enrichment.setKeptLocal('person', 'p1', kept))?.kept_local).toBe(kept);

		expect(api.put).toHaveBeenCalledWith('/stash-boxes/enrichment/person/p1/keep-local', {
			body: { kept_local: kept }
		});
		expect(said).toHaveBeenCalledWith(words, { tone: 'success' });
	});

	it("says a refusal in the server's words where it gave any", async () => {
		vi.mocked(api.put).mockRejectedValueOnce(new ApiError(403, 'no', 'Only an admin can do that'));
		expect(await enrichment.setKeptLocal('person', 'p1', true)).toBeNull();
		expect(said).toHaveBeenLastCalledWith('Only an admin can do that', {
			tone: 'error',
			failure: expect.anything()
		});

		vi.mocked(api.put).mockRejectedValueOnce(new TypeError('dropped'));
		await enrichment.setKeptLocal('person', 'p1', true);
		expect(said).toHaveBeenLastCalledWith("The enrichment choice couldn't be changed", {
			tone: 'error',
			failure: expect.anything()
		});
	});

	it('is said as a refusal when somebody asks anyway', () => {
		expect(enrichment.sayKeptLocal()).toBe(true);
		expect(said).toHaveBeenCalledWith(enrichment.KEPT_LOCAL_SAID, {
			tone: 'error',
			icon: 'shield'
		});
	});
});

describe('the stash-boxes a menu offers', () => {
	it('are the switched-on ones, asked for once however many menus open', async () => {
		vi.mocked(api.get).mockResolvedValue({
			boxes: [
				{ name: 'StashDB', slug: 'stashdb', enabled: true },
				{ name: 'FansDB', slug: 'fansdb', enabled: false },
				{ name: 'Unnamed', slug: null, enabled: true }
			]
		} as never);

		enrichment.loadEnrichBoxes();
		enrichment.loadEnrichBoxes();
		await settled();
		enrichment.loadEnrichBoxes();

		expect(enrichment.enrichBoxes()).toEqual([{ word: 'stashdb', name: 'StashDB' }]);
		expect(api.get).toHaveBeenCalledTimes(1);

		enrichment.forgetEnrichBoxes();
		expect(enrichment.enrichBoxes()).toEqual([]);
		enrichment.loadEnrichBoxes();
		await settled();
		expect(api.get).toHaveBeenCalledTimes(2);
	});

	it('are none where they could not be read', async () => {
		vi.mocked(api.get).mockRejectedValue(new Error('no'));
		enrichment.loadEnrichBoxes();
		await settled();
		expect(enrichment.enrichBoxes()).toEqual([]);
	});

	it('become a row each under one for all of them', () => {
		const asked: unknown[] = [];
		const rows = enrichment.autoEnrichRows([{ word: 'stashdb', name: 'StashDB' }], (ids, box) =>
			asked.push([ids, box])
		);

		expect(rows.map((row) => row.label)).toEqual(['All stash-boxes', 'StashDB']);
		for (const row of rows) row.run?.(['f1']);
		expect(asked).toEqual([
			[['f1'], 'all'],
			[['f1'], 'stashdb']
		]);
	});
});

describe('the song lookup', () => {
	it('is asked about once, and offered under its own name', async () => {
		vi.mocked(api.get).mockResolvedValue({
			source: 'acoustid',
			label: 'AcoustID',
			ready: true
		} as never);

		enrichment.loadSongLookup();
		enrichment.loadSongLookup();
		await settled();

		expect(api.get).toHaveBeenCalledTimes(1);
		const found = enrichment.songLookup()!;
		expect(found).toEqual({ word: 'acoustid', name: 'AcoustID', ready: true });
		const run = vi.fn();
		expect(enrichment.songLookupRow(found, run).label).toBe('AcoustID');
		const again = enrichment.songAgainRow(found, run);
		expect(again.label).toBe('Ask AcoustID again');
		again.run?.(['f1']);
		expect(run).toHaveBeenCalledWith(['f1']);
	});
});

describe('the rows of a wall', () => {
	it('are each asked about once, and drawn as nothing until the answer', async () => {
		vi.mocked(api.get).mockImplementation((async (path: string) =>
			path.endsWith('/p1')
				? state('p1', { kept_local: true, refused: true, why: 'Kept local' })
				: state('p2')) as never);
		const rows = new enrichment.EntityEnrichment('person');

		expect(rows.of('p1')).toBeNull();
		expect(rows.anyRefused(['p1', 'p2'])).toBe(false);
		await settled();

		expect(rows.anyRefused(['p1', 'p2'])).toBe(true);
		expect(rows.allKeptLocal(['p1', 'p2'])).toBe(false);
		expect(rows.allKeptLocal(['p1'])).toBe(true);
		expect(rows.allKeptLocal([])).toBe(false);
		expect(rows.why(['p2', 'p1'])).toBe('Kept local');
		expect(rows.why(['p2'])).toBeUndefined();
		rows.ask(undefined);
		expect(rows.of(undefined)).toBeNull();
		expect(api.get).toHaveBeenCalledTimes(2);
	});

	it('take what a press just decided, only for the row it was about', () => {
		vi.mocked(api.get).mockResolvedValue(null as never);
		const rows = new enrichment.EntityEnrichment('person');

		rows.mark(['p1', 'p2'], null);
		rows.mark(['p1', 'p2'], state('p1', { kept_local: true }));

		expect(rows.of('p1')?.kept_local).toBe(true);
		expect(rows.of('p2')).toBeNull();
	});

	it('are asked about again when the library changes', async () => {
		vi.mocked(api.get).mockResolvedValue(state('p1') as never);
		const rows = new enrichment.EntityEnrichment('person');
		const stop = $effect.root(() => rows.follow());
		flushSync();
		rows.ask('p1');
		await settled();

		vi.mocked(api.get).mockResolvedValue(state('p1', { refused: true }) as never);
		libraryChanges.changed();
		flushSync();
		await settled();

		expect(rows.of('p1')?.refused).toBe(true);
		stop();
	});
});
