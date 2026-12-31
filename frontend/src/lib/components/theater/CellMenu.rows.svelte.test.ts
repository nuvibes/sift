/* A cell's menu as somebody opens it with a right-click, and the row of cell buttons at the head
 * of the filter panel: what each says and what each press does to the wall. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/player/playback', async () => {
	const real = await vi.importActual<typeof import('$lib/player/playback')>('$lib/player/playback');
	return { ...real, attach: () => ({ detach: () => {} }) };
});

const copied = vi.hoisted(() => vi.fn(async () => true));
const kept = vi.hoisted(() => ({ last: vi.fn(async () => {}), shot: vi.fn(async () => {}) }));
vi.mock('$lib/player/snapshot', async () => {
	const real = await vi.importActual<typeof import('$lib/player/snapshot')>('$lib/player/snapshot');
	return { ...real, keepTheLast: kept.last, takeShot: kept.shot };
});
vi.mock('$lib/shell/clipboard', () => ({ copyText: copied }));

const cutting = vi.hoisted(() => vi.fn());
vi.mock('$lib/edit/edit.svelte', async () => ({
	...(await vi.importActual<typeof import('$lib/edit/edit.svelte')>('$lib/edit/edit.svelte')),
	clipTheStretch: cutting
}));

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(async () => ({ items: [], total: 0 })), post: vi.fn(async () => ({})) }
}));

import CellView from './CellView.svelte';
import CellChoice from './CellChoice.svelte';
import { Wall, showing } from '$lib/theater/wall.svelte';
import { Cell, type Playable } from '$lib/theater/cell.svelte';
import type { PlaybackPlan } from '$lib/player/playback';
import { loopModeLabel, nextLoopMode } from '$lib/player/loop-modes';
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

/* A flyout row opened the way a pointer opens it (see `ContextMenuItem`'s own test). */
function flyOut(label: string): void {
	/* Its text ends on the flyout's arrow, so it is found by its label alone. */
	const opener = rows().find(
		(one) => one.querySelector('.said > span')?.textContent?.trim() === label
	)!;
	opener.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 0 }));
	opener.dispatchEvent(new MouseEvent('pointerup', { bubbles: true, button: 0 }));
	opener.click();
	flushSync();
}

async function openMenu(plan: PlaybackPlan = PLAN): Promise<{
	wall: Wall;
	picked: ReturnType<typeof vi.fn>;
	filled: ReturnType<typeof vi.fn>;
}> {
	const wall = new Wall();
	const cell = wall.all[0];
	cell.playing = playable('a');
	cell.plan = plan;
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
			'Hear only this cell',
			'Unmute',
			'Play the next file after',
			'Choose what this cell plays',
			'Copy filename'
		])
			expect(row(label)).toBeTruthy();
	});

	it('puts Randomize, Hear only this cell and Full screen first, then a line, then the rest', async () => {
		await openMenu();
		const named = rows().map((one) => one.querySelector('.said > span')?.textContent?.trim() ?? '');
		expect(named.slice(0, 3)).toEqual(['Randomize', 'Hear only this cell', 'Full screen']);
		const first = rows()[2].closest('.menu-group');
		expect(first?.contains(rows()[3]), 'no line after the first three').toBe(false);
	});

	const SIZES = [
		{
			url: '/a/full',
			label: 'Original',
			detail: null,
			height: 1080,
			auto: false,
			smooth: true,
			route: 'direct'
		},
		{
			url: '/a/small',
			label: '720p',
			detail: 'smaller',
			height: 720,
			auto: false,
			smooth: true,
			route: 'direct'
		}
	];

	it('offers Clip, Screenshot and Quality straight after the three', async () => {
		await openMenu({ ...PLAN, qualities: SIZES });
		const named = rows().map((one) => one.querySelector('.said > span')?.textContent?.trim() ?? '');
		expect(named.slice(3, 6)).toEqual(['Clip', 'Screenshot', 'Quality']);
	});

	it('takes a screenshot of the cell as the drawer does', async () => {
		await openMenu();
		row('Screenshot').click();
		expect(kept.shot).toHaveBeenCalledWith('frame', expect.objectContaining({ of: 'a' }));
	});

	it('clips the last seconds from where the cell is playing, as the drawer does', async () => {
		const { wall } = await openMenu();
		wall.all[0].position = 12;
		flyOut('Clip');
		await vi.waitFor(() => row('Last 10 seconds'));
		row('Last 10 seconds').click();
		expect(kept.last).toHaveBeenCalledWith('a', 12, 10);
	});

	it('changes the size through the act the drawer calls, which the cell view installs', async () => {
		const { wall } = await openMenu({ ...PLAN, qualities: SIZES });
		const cell = wall.all[0];
		expect(cell.changeQuality, 'nothing installed the size change: Quality did nothing').not.toBe(
			null
		);
		flyOut('Quality');
		/* One size of several, so a radio row. */
		const smaller = () =>
			[...document.querySelectorAll<HTMLElement>('[role="menuitemradio"]')].find((one) =>
				one.textContent?.includes('720p (smaller)')
			);
		await vi.waitFor(() => expect(smaller()).toBeTruthy());
		smaller()!.click();
		expect(cell.quality).toEqual(SIZES[1]);
		expect(document.querySelector('video')?.getAttribute('src') ?? '').toContain('/a/small');
	});

	it('leaves Clip and Quality out for a file with one size that is not a video', async () => {
		const { wall } = await openMenu();
		expect(wall.all[0].playing?.media_type).toBe('video');
		const named = rows().map((one) => one.querySelector('.said > span')?.textContent?.trim() ?? '');
		expect(named).not.toContain('Quality');
		expect(named).toContain('Clip');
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
		row('Hear only this cell').click();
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
			expect(shown).toHaveBeenCalledWith("Sift couldn't copy the filename", { tone: 'error' })
		);
	});

	it('grows the wall by a cell', async () => {
		const { wall } = await openMenu();
		const spawned = vi.spyOn(wall, 'spawn');
		row('Add a cell').click();
		expect(spawned).toHaveBeenCalledTimes(1);
	});

	/** A row of a flyout, once it is drawn: a plain row or one choice of several. */
	async function choice(label: string): Promise<HTMLElement> {
		const found = () =>
			[
				...document.querySelectorAll<HTMLElement>(
					'[role="menuitem"], [role="menuitemradio"], [role="menuitemcheckbox"]'
				)
			].find((one) => one.textContent?.trim().endsWith(label));
		await vi.waitFor(() => expect(found()).toBeTruthy());
		return found()!;
	}

	it('stops this cell alone while the wall plays', async () => {
		const { wall } = await openMenu();
		wall.togglePause();
		flushSync();
		const was = wall.all[0].paused;
		row(was ? 'Play' : 'Pause').click();
		expect(wall.all[0].paused).toBe(!was);
		expect(wall.paused).toBe(false);
	});

	it('goes back to the file before', async () => {
		vi.spyOn(Cell.prototype, 'hasBack', 'get').mockReturnValue(true);
		const { wall } = await openMenu();
		const back = vi.spyOn(wall.all[0], 'back').mockResolvedValue();
		row('Previous').click();
		expect(back).toHaveBeenCalledTimes(1);
	});

	it('changes what happens at the end, the order and the facts, each on its own row', async () => {
		const { wall } = await openMenu();
		const cell = wall.all[0];
		const after = nextLoopMode(cell.endBehaviour);
		row(loopModeLabel(after)).click();
		expect(cell.endBehaviour).toBe(after);

		const order = cell.ordering;
		(await choice('Shuffle')).click();
		expect(cell.ordering).not.toBe(order);

		(await choice('Stats for nerds')).click();
		expect(cell.factsOpen).toBe(true);
	});

	it('marks a loop where the cell is, and saves it once both ends are marked', async () => {
		const { wall } = await openMenu();
		const cell = wall.all[0];
		cell.position = 2;
		row('Set the loop start').click();
		expect(cell.loop.a).toBe(2);
		cell.loop.mark('a', 5.5);
		flushSync();

		cutting.mockResolvedValueOnce({ made: true });
		row('Save as Loop').click();
		await vi.waitFor(() =>
			expect(shown).toHaveBeenCalledWith('Saving the part you marked as a Loop', {
				tone: 'success'
			})
		);
		expect(cutting).toHaveBeenCalledWith('a', 2000, 3500, { asLoop: true });
	});

	it('says why a loop was not saved', async () => {
		const { wall } = await openMenu();
		wall.all[0].loop.mark('a', 1);
		wall.all[0].loop.mark('a', 2);
		flushSync();
		cutting.mockResolvedValueOnce({ made: false, because: 'The disk is full.' });
		row('Save as Loop').click();
		await vi.waitFor(() =>
			expect(shown).toHaveBeenCalledWith('The disk is full.', { tone: 'error' })
		);
	});

	it('plays one kind of media', async () => {
		const { wall } = await openMenu();
		const cell = wall.all[0];
		const only = vi.spyOn(cell, 'playOnly');
		flyOut('Media type');
		(await choice('Everything')).click();
		expect(only).toHaveBeenCalledWith('all');
	});

	it('holds the cell to a shape', async () => {
		const { wall } = await openMenu();
		flyOut('Shape');
		(await choice('Square (1:1)')).click();
		expect(wall.all[0].aspect).toBe('square');
	});

	it('duplicates this cell, and takes it off the wall', async () => {
		const { wall } = await openMenu();
		const twice = vi.spyOn(wall, 'duplicate');
		const gone = vi.spyOn(wall, 'remove');
		row('Duplicate cell').click();
		flushSync();
		expect(twice).toHaveBeenCalledWith(0);
		(await choice('Remove this cell')).click();
		expect(gone).toHaveBeenCalledWith(0);
	});

	it('hands "Choose what this cell plays" to the screen', async () => {
		const { picked } = await openMenu();
		row('Choose what this cell plays').click();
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
