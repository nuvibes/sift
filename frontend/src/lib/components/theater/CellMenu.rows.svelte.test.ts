/* A cell's menu as somebody opens it with a right-click, and the row of cell buttons at the head
 * of the filter panel: what each says and what each press does to the wall. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/player/playback', async () => {
	const real = await vi.importActual<typeof import('$lib/player/playback')>('$lib/player/playback');
	return { ...real, attach: () => ({ detach: () => {} }) };
});

const copied = vi.hoisted(() => vi.fn(async () => true));
vi.mock('$lib/shell/clipboard', () => ({ copyText: copied }));

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(async () => ({ items: [], total: 0 })), post: vi.fn(async () => ({})) }
}));

import CellView from './CellView.svelte';
import CellChoice from './CellChoice.svelte';
import { Wall, showing } from '$lib/theater/wall.svelte';
import type { Playable } from '$lib/theater/cell.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

const PLAN = {
	route: 'direct' as const,
	reason: '',
	copy_kind: null,
	url: '/api/assets/a/stream',
	scale_height: null,
	projected_realtime: null,
	streamable: true,
	duration_ms: 1000,
	resume_ms: null,
	view_at_ms: 2000,
	qualities: [],
	unreadable: null,
	scan_queued: false
};

function playable(id: string): Playable {
	return {
		id,
		media_type: 'video',
		duration_ms: 1000,
		thumb: true,
		width: 1920,
		height: 1080,
		art: null,
		original_filename: 'harbour at dusk.mp4',
		favorite: false,
		rating: null,
		concealed: false
	};
}

let host: HTMLElement | undefined;
let running: Record<string, unknown> | undefined;
let shown: ReturnType<typeof vi.spyOn>;

beforeEach(() => {
	vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
	shown = vi.spyOn(toasts, 'show');
});

afterEach(() => {
	if (running) void unmount(running);
	running = undefined;
	host?.remove();
	document.body.innerHTML = '';
	showing.wall = null;
	vi.restoreAllMocks();
});

function rows(): HTMLElement[] {
	return [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')];
}

function row(label: string): HTMLElement {
	/* A row's text carries its icon's name ahead of its label. */
	const found = rows().find((one) => one.textContent?.trim().endsWith(label));
	if (!found) throw new Error(`no row ${label} among ${rows().map((one) => one.textContent)}`);
	return found;
}

async function openMenu(): Promise<{
	wall: Wall;
	picked: ReturnType<typeof vi.fn>;
	filled: ReturnType<typeof vi.fn>;
}> {
	const wall = new Wall();
	const cell = wall.all[0];
	cell.playing = playable('a');
	cell.plan = PLAN;
	cell.state = 'ready';
	const picked = vi.fn();
	const filled = vi.fn();
	host = document.createElement('div');
	document.body.append(host);
	running = mount(CellView, {
		target: host,
		props: {
			wall,
			cell,
			index: 0,
			marksUp: true,
			chromeUp: true,
			numbered: true,
			onpick: picked,
			onfullscreen: filled,
			place: '1 / 1 / span 1 / span 1'
		}
	});
	flushSync();
	host
		.querySelector('[data-context-menu-trigger]')
		?.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, clientX: 40, clientY: 40 }));
	await vi.waitFor(() => expect(rows().length).toBeGreaterThan(0), { timeout: 5000 });
	return { wall, picked, filled };
}

describe("a cell's menu", () => {
	it('offers transport, sound, what it plays, and the file', async () => {
		await openMenu();
		/* A new wall stands still and silent, so the rows offer to play and to unmute. */
		for (const label of [
			'Play',
			'Next',
			'Hear only this',
			'Unmute',
			'Move on after',
			'What it plays',
			'Copy filename'
		])
			expect(row(label)).toBeTruthy();
	});

	it('puts Randomize, Hear only this and Full screen first, then a line, then the rest', async () => {
		await openMenu();
		const named = rows().map((one) => one.querySelector('.said > span')?.textContent?.trim() ?? '');
		expect(named.slice(0, 3)).toEqual(['Randomize', 'Hear only this', 'Full screen']);
		const first = rows()[2].closest('.menu-group');
		expect(first?.contains(rows()[3]), 'no line after the first three').toBe(false);
	});

	it('draws another file at random on Randomize', async () => {
		const { wall } = await openMenu();
		const drawn = vi.spyOn(wall.all[0], 'somethingElse').mockResolvedValue();
		rows()[0].click();
		expect(drawn).toHaveBeenCalledTimes(1);
	});

	it('fills the screen on Full screen, having chosen the cell', async () => {
		const { wall, filled } = await openMenu();
		wall.focused = 1;
		row('Full screen').click();
		expect(filled).toHaveBeenCalledTimes(1);
		expect(wall.focused).toBe(0);
	});

	it('hears only this cell', async () => {
		const { wall } = await openMenu();
		const solo = vi.spyOn(wall, 'solo');
		row('Hear only this').click();
		expect(solo).toHaveBeenCalledWith(0);
	});

	it('starts the whole wall on Play while the wall stands still', async () => {
		const { wall } = await openMenu();
		expect(wall.paused).toBe(true);
		row('Play').click();
		expect(wall.paused).toBe(false);
		expect(wall.all[0].paused).toBe(false);
	});

	it('unmutes the cell', async () => {
		const { wall } = await openMenu();
		const toggled = vi.spyOn(wall, 'toggleMute');
		row('Unmute').click();
		expect(toggled).toHaveBeenCalledWith(0);
	});

	it("copies the playing file's name, and says so", async () => {
		copied.mockResolvedValue(true);
		await openMenu();
		row('Copy filename').click();
		await vi.waitFor(() =>
			expect(shown).toHaveBeenCalledWith('Filename copied', { tone: 'success' })
		);
		expect(copied).toHaveBeenCalledWith('harbour at dusk.mp4');
	});

	it('says so when the name could not be copied', async () => {
		copied.mockResolvedValue(false);
		await openMenu();
		row('Copy filename').click();
		await vi.waitFor(() =>
			expect(shown).toHaveBeenCalledWith("That name couldn't be copied", { tone: 'error' })
		);
	});

	it('grows the wall by a cell', async () => {
		const { wall } = await openMenu();
		const spawned = vi.spyOn(wall, 'spawn');
		row('Add a cell').click();
		expect(spawned).toHaveBeenCalledTimes(1);
	});

	it('hands "What it plays" to the screen', async () => {
		const { picked } = await openMenu();
		row('What it plays').click();
		expect(picked).toHaveBeenCalledTimes(1);
	});
});

describe('the cell buttons over the filter panel', () => {
	function draw(): HTMLElement {
		host = document.createElement('div');
		document.body.append(host);
		running = mount(CellChoice, { target: host });
		flushSync();
		return host;
	}

	function press(where: HTMLElement, name: string): void {
		const found = [...where.querySelectorAll('button')].find(
			(one) => one.textContent?.trim() === name
		);
		found?.click();
		flushSync();
	}

	it('draws nothing for a wall of one', () => {
		showing.wall = new Wall();
		showing.wall.setLayout('single');
		expect(draw().querySelector('[role="group"]')).toBeNull();
	});

	it('names every cell, and a press chooses which one the filter is for', () => {
		const wall = new Wall();
		wall.setLayout('grid');
		showing.wall = wall;
		const where = draw();
		const names = [...where.querySelectorAll('button')].map((one) => one.textContent?.trim());
		expect(names).toEqual(['All cells', 'Cell 1', 'Cell 2', 'Cell 3', 'Cell 4']);

		press(where, 'Cell 3');
		expect(wall.focused).toBe(2);
		press(where, 'All cells');
		expect(wall.everyCell).toBe(true);
	});
});
