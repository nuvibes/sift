import { afterEach, describe, expect, it } from 'vitest';

import { storeWall, takeStoredWall, type KeptWall } from './kept';
import type { Playable, SavedCell } from './cell.svelte';
import { asFile } from './plays';

const CELL = { source: 'tag:cars', media_kind: 'video_gif' } as SavedCell;

function wall(): KeptWall {
	return {
		preset: { layout: 'single', shape: { rows: 1, cols: 1, slots: [] }, cells: [CELL] },
		playing: [
			{
				id: 'k',
				at: 9,
				seed: 3,
				plays: asFile({ id: 'k', original_filename: 'beach.mp4' } as Playable)
			}
		],
		runs: [{ empty: false, list: [{ kind: 'file', id: 'k' }] }],
		draws: false,
		focused: 0,
		vaultOpen: true
	};
}

afterEach(() => sessionStorage.clear());

describe('the wall kept in the tab', () => {
	it('comes back with ids and positions, and no file record', () => {
		storeWall('a', wall());
		expect(sessionStorage.getItem('sift.theater.kept.a'), 'a file name was stored').not.toContain(
			'beach'
		);

		const back = takeStoredWall('a');

		expect(back?.playing).toEqual([{ id: 'k', at: 9, seed: 3 }]);
		expect(back?.preset.cells).toEqual([CELL]);
		expect(back?.runs).toEqual([{ empty: false, list: [{ kind: 'file', id: 'k' }] }]);
		expect(back?.draws).toBe(false);
		expect(back?.vaultOpen, 'the server judges each file again').toBe(false);
		expect(takeStoredWall('a'), 'it was read twice').toBeNull();
	});

	it('keeps Video and GIF chosen over a handed list, and plays all of an older wall', () => {
		const kept = wall();
		kept.runs = [{ ...kept.runs[0], kind: 'video_gif' }, kept.runs[0]];
		storeWall('a', kept);
		expect(takeStoredWall('a')?.runs.map((run) => run.kind)).toEqual(['video_gif', undefined]);
	});

	it('keeps the Loop a cell carried by id, and reads a wall without one as files', () => {
		const kept = wall();
		kept.playing = [
			{
				id: 'k',
				at: 6,
				seed: null,
				loop: 'l1',
				plays: {
					kind: 'loop',
					file: { id: 'k', original_filename: 'beach.mp4' } as Playable,
					loop: { id: 'l1', name: 'the wave', from: 5, to: 9 }
				}
			}
		];
		storeWall('a', kept);
		expect(sessionStorage.getItem('sift.theater.kept.a'), "a Loop's name was stored").not.toContain(
			'wave'
		);

		expect(takeStoredWall('a')?.playing).toEqual([{ id: 'k', at: 6, seed: null, loop: 'l1' }]);

		const old = '{"preset":{"layout":"x","cells":[]},"playing":[{"id":"k","at":9,"seed":3}]}';
		sessionStorage.setItem('sift.theater.kept.a', old);
		expect(takeStoredWall('a')?.playing[0]).toEqual({ id: 'k', at: 9, seed: 3 });

		const odd = '{"preset":{"layout":"x","cells":[]},"playing":[{"id":"k","loop":7}]}';
		sessionStorage.setItem('sift.theater.kept.a', odd);
		expect(takeStoredWall('a')?.playing[0], 'a Loop id that is not one was believed').toEqual({
			id: 'k',
			at: 0,
			seed: null
		});
	});

	it('reads a wall without what its cells were handed, and drops what is not a list of ids', () => {
		const key = 'sift.theater.kept.a';
		sessionStorage.setItem(key, '{"preset":{"layout":"x","cells":[]},"playing":[]}');
		const old = takeStoredWall('a');
		expect(old?.runs).toEqual([]);
		expect(old?.draws, 'a wall that says nothing draws, as every wall once did').toBe(true);

		const runs = [4, { empty: 1, list: 'k' }, { empty: true, list: [{ kind: 'x', id: 'k' }, {}] }];
		sessionStorage.setItem(
			key,
			JSON.stringify({ preset: { layout: 'x', cells: [] }, playing: [], runs, draws: false })
		);
		expect(takeStoredWall('a')?.runs).toEqual([
			{ empty: false, list: null },
			{ empty: false, list: null },
			{ empty: true, list: [] }
		]);
	});

	it('is read only by the account that wrote it', () => {
		storeWall('a', wall());

		expect(takeStoredWall('b')).toBeNull();
	});

	it('is forgotten when told to', () => {
		storeWall('a', wall());
		storeWall('a', null);

		expect(takeStoredWall('a')).toBeNull();
	});

	it('refuses what it cannot read rather than handing a cell half a wall', () => {
		const key = 'sift.theater.kept.a';
		for (const raw of ['{', '[]', '{"preset":{"layout":"x","cells":[null]},"playing":[]}']) {
			sessionStorage.setItem(key, raw);
			expect(takeStoredWall('a'), raw).toBeNull();
		}
		sessionStorage.setItem(key, '{"preset":{"layout":"x","cells":[]},"playing":[{"id":""}, 4]}');
		expect(takeStoredWall('a')?.playing).toEqual([null, null]);
	});
});
