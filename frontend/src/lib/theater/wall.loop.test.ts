/* A wall whose cells carry Loops: dealt across the cells, copied, and kept across leaving Theater
 * and a reload, by id only. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import { api, ApiError } from '$lib/api/client';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { Cell } from './cell.svelte';
import { LAYOUTS } from './layouts';
import { handedLoops } from './plays';
import { showing, Wall } from './wall.svelte';

function file(id: string) {
	return { id, media_type: 'video', duration_ms: 60_000, original_filename: `${id}.mp4` };
}

const LOOPS: Record<string, unknown> = {
	l1: { id: 'l1', asset_id: 'v1', name: 'the wave', start_ms: 5000, end_ms: 9000 },
	l2: { id: 'l2', asset_id: 'v1', name: null, start_ms: 20_000, end_ms: 24_000 },
	l3: { id: 'l3', asset_id: 'v2', name: 'second pass', start_ms: 1000, end_ms: 3000 }
};

const STORED = 'sift.theater.kept.account-a';
const ONE = LAYOUTS.find((one) => one.shape.slots.length === 1)!.shape;

beforeEach(() => {
	session.viewer = { id: 'account-a' } as Viewer;
	sessionStorage.clear();
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/assets') return { items: [], total: 0 };
		if (path === '/settings') return { sections: [] };
		const [, kind, id] = path.split('/');
		if (kind === 'loops') {
			if (LOOPS[id] === undefined) throw new ApiError(404, 'not found');
			return LOOPS[id];
		}
		return file(id);
	});
	vi.spyOn(api, 'post').mockImplementation(async (path: string) =>
		path.endsWith('/playback') || path.includes('/assets/')
			? { route: 'direct', streamable: true, url: '/stream', reason: '' }
			: undefined
	);
});

afterEach(() => {
	showing.resumeChanged(false);
	showing.drop(false);
	showing.handed = null;
	session.viewer = undefined;
	sessionStorage.clear();
	vi.restoreAllMocks();
});

function carriedLoops(wall: Wall): (string | null)[] {
	return wall.cells.map((cell) => {
		const plays = cell.plays;
		return plays?.kind === 'loop' ? plays.loop.id : null;
	});
}

describe('Loops handed to a wall', () => {
	it('gives each cell the next Loop in order, two Loops of one file side by side', async () => {
		const wall = new Wall();
		await wall.open();

		wall.playList(handedLoops(['l1', 'l2', 'l3']));

		await vi.waitFor(() => expect(carriedLoops(wall)).toEqual(['l1', 'l2', 'l3']));
		expect(wall.cells.map((cell) => cell.playing?.id)).toEqual(['v1', 'v1', 'v2']);
	});

	it('copies a cell handed one Loop onto that Loop', async () => {
		const wall = new Wall();
		wall.reshape(ONE);
		await wall.open();
		wall.playList(handedLoops(['l1']));
		await vi.waitFor(() => expect(carriedLoops(wall)).toEqual(['l1']));

		wall.duplicate(0);

		await vi.waitFor(() => expect(carriedLoops(wall)).toEqual(['l1', 'l1']));
	});

	it('copies a cell that carries a Loop without a list onto the same Loop', async () => {
		const wall = new Wall();
		wall.reshape(ONE);
		await wall.cells[0].resumeOn(new Cell().saved, { kind: 'loop', id: 'l3' });

		wall.duplicate(0);

		await vi.waitFor(() => expect(carriedLoops(wall)).toEqual(['l3', 'l3']));
	});
});

describe('a wall of Loops put away', () => {
	async function onALoop(): Promise<Wall> {
		const wall = showing.ensure();
		wall.reshape(ONE);
		wall.resumes = true;
		await wall.cells[0].resumeOn(new Cell().saved, { kind: 'loop', id: 'l1' });
		wall.cells[0].position = 7;
		return wall;
	}

	it('comes back on the Loop, from where it had reached, after leaving Theater', async () => {
		await onALoop();
		showing.drop(false);
		const takeOver = vi.spyOn(Cell.prototype, 'takeOver').mockResolvedValue();

		showing.ensure();

		expect(takeOver.mock.calls[0][1]).toMatchObject({ kind: 'loop', loop: { id: 'l1' } });
		expect(takeOver.mock.calls[0][2]).toBe(7);
	});

	it('is written to the tab by the ids of the file and the Loop, never a name', async () => {
		const wall = await onALoop();

		window.dispatchEvent(new Event('pagehide'));

		const raw = sessionStorage.getItem(STORED) ?? '';
		expect(JSON.parse(raw).playing[0]).toEqual({
			id: 'v1',
			loop: 'l1',
			at: 7,
			seed: wall.cells[0].seed
		});
		expect(raw, "a Loop's name was written into the browser").not.toContain('the wave');
		expect(raw).not.toContain('v1.mp4');
	});

	it('asks for the Loop by id after a reload', async () => {
		await onALoop();
		window.dispatchEvent(new Event('pagehide'));
		const stored = sessionStorage.getItem(STORED) as string;
		showing.drop(false);
		showing.resumeChanged(false);
		sessionStorage.setItem(STORED, stored);
		const resumeOn = vi.spyOn(Cell.prototype, 'resumeOn').mockResolvedValue();

		showing.ensure();

		expect(resumeOn.mock.calls[0].slice(1, 4)).toEqual([{ kind: 'loop', id: 'l1' }, 7, null]);
	});

	it('reads a wall stored before a cell could carry a Loop as files, for good', () => {
		const old = {
			preset: { layout: 'single', cells: [new Cell().saved] },
			playing: [{ id: 'clip-1', at: 40, seed: null }],
			focused: 0
		};
		sessionStorage.setItem(STORED, JSON.stringify(old));
		const resumeOn = vi.spyOn(Cell.prototype, 'resumeOn').mockResolvedValue();

		showing.ensure();

		expect(resumeOn.mock.calls[0].slice(1, 4)).toEqual([{ kind: 'file', id: 'clip-1' }, 40, null]);
	});

	it('keeps a file, not a Loop, once the marks were cleared in the cell', async () => {
		const wall = await onALoop();
		wall.cells[0].loop.clear();

		window.dispatchEvent(new Event('pagehide'));

		const kept = JSON.parse(sessionStorage.getItem(STORED) ?? '{}').playing[0];
		expect(kept.id).toBe('v1');
		expect(kept.loop).toBeUndefined();
	});
});
