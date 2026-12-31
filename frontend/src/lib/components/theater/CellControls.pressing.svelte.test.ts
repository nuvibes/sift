// SPDX-License-Identifier: AGPL-3.0-or-later
/* What each control on a cell's bar does to the cells it reaches. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ clip: vi.fn(), show: vi.fn(), corner: vi.fn() }));
vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(async () => ({ items: [], total: 0 })), post: vi.fn(async () => ({})) }
}));
vi.mock('$lib/edit/edit.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	clipTheStretch: mocks.clip
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/theater/corner', () => ({ toCorner: mocks.corner }));

import { stage } from '$lib/components/shell/stage.svelte';
import { words } from '$lib/design/testing.svelte';
import { ACTS } from '$lib/player/acts';
import { loopModeLabel, nextLoopMode } from '$lib/player/loop-modes';
import { MEDIA_KIND_LABELS, Wall } from '$lib/theater/wall.svelte';
import CellControls from './CellControls.svelte';

let host: HTMLElement;
let running: Record<string, unknown> | undefined;

const VIDEO = { id: 'v1', media_type: 'video' } as never;

function draw({ every = false, playing = VIDEO, position = 12 } = {}) {
	const wall = new Wall();
	wall.focused = 0;
	if (every) wall.focusEvery();
	const cell = wall.all[0];
	cell.playing = playing;
	host = document.body.appendChild(document.createElement('div'));
	running = mount(CellControls, {
		target: host,
		props: { wall, cell, index: 0, position, duration: 60, onseek: () => {}, filled: true }
	});
	flushSync();
	press('More controls');
	return { wall, cell };
}

function control(name: string): HTMLButtonElement {
	const found = [...host.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => one.getAttribute('aria-label') === name || words(one) === name
	);
	if (!found) throw new Error(`no control called ${name}`);
	return found;
}

function press(name: string): void {
	control(name).click();
	flushSync();
}

beforeEach(() => {
	for (const one of Object.values(mocks)) one.mockReset();
	vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
});

afterEach(() => {
	if (running) void unmount(running);
	running = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

describe('Play', () => {
	it('lets the whole wall go when the whole wall is held', () => {
		const { wall, cell } = draw();
		wall.paused = true;
		flushSync();
		press('Play');
		expect(wall.paused).toBe(false);
		expect(cell.paused).toBe(false);
	});

	it('sends every cell the way the one on the bar goes', () => {
		const { wall } = draw({ every: true });
		wall.paused = false;
		wall.cells[1].paused = true;
		flushSync();
		press('Pause');
		expect(wall.cells.every((one) => one.paused)).toBe(true);
	});
});

describe('the sound', () => {
	it('is put off and on for the cells it is on, and one can be heard alone', () => {
		const { wall, cell } = draw();
		const muted = vi.spyOn(wall, 'setMuted');
		const solo = vi.spyOn(wall, 'solo');
		const before = wall.masterMuted || cell.muted;
		press(before ? ACTS.unmute : ACTS.mute);
		expect(muted).toHaveBeenCalledWith(wall.addressedAt, !before);
		press('Hear only cell 1');
		expect(solo).toHaveBeenCalledWith(0);
	});
});

describe('a marked stretch', () => {
	it('is marked start then end, and saved as a Loop to the millisecond', async () => {
		mocks.clip.mockResolvedValue({ made: true });
		const { cell } = draw();
		expect(control('Set the start and end of a loop to save it').disabled).toBe(true);
		press('Set the loop start');
		expect(cell.loop.a).toBe(12);
		cell.loop.moveTo('b', 14.5);
		flushSync();
		press(ACTS.saveLoop);
		await vi.waitFor(() => expect(mocks.show).toHaveBeenCalled());
		expect(mocks.clip).toHaveBeenCalledWith('v1', 12_000, 2500, { asLoop: true });
		expect(mocks.show.mock.calls[0][1]).toEqual({ tone: 'success' });
	});

	it('says why it could not be saved', async () => {
		mocks.clip.mockResolvedValue({ made: false, because: 'That file is gone' });
		const { cell } = draw();
		press('Set the loop start');
		cell.loop.moveTo('b', 20);
		flushSync();
		press(ACTS.saveLoop);
		await vi.waitFor(() =>
			expect(mocks.show).toHaveBeenCalledWith('That file is gone', { tone: 'error' })
		);
		flushSync();
		expect(control(ACTS.saveLoop).disabled).toBe(false);
	});
});

describe('what a cell plays next', () => {
	it('is something else, in another order, or again, for every cell when All is on', () => {
		const { wall, cell } = draw({ every: true });
		const other = wall.cells.map((one) =>
			vi.spyOn(one, 'somethingElse').mockResolvedValue(undefined as never)
		);
		press(`${ACTS.randomize} in all cells`);
		for (const one of other) expect(one).toHaveBeenCalledTimes(1);

		const next = nextLoopMode(cell.endBehaviour);
		press(loopModeLabel(cell.endBehaviour));
		expect(wall.cells.every((one) => one.endBehaviour === next)).toBe(true);
	});

	it('is of the kind that was pressed, from the start of the new list', () => {
		const { wall } = draw({ every: true });
		const restarts = wall.cells.map((one) =>
			vi.spyOn(one, 'restart').mockResolvedValue(undefined as never)
		);
		for (const kind of ['all', 'video_gif'] as const) {
			press(MEDIA_KIND_LABELS[kind]);
			expect(wall.cells.every((one) => one.mediaKind === kind)).toBe(true);
			expect(control(MEDIA_KIND_LABELS[kind]).getAttribute('aria-pressed')).toBe('true');
		}
		for (const one of restarts) expect(one).toHaveBeenCalledTimes(2);
	});
});

describe('one panel under the bar at a time', () => {
	const SIZES = {
		url: '/a',
		qualities: [
			{ url: '/a', label: 'Original', detail: '4K' },
			{ url: '/b', label: '720p' }
		]
	};

	it('opens the sizes, says which is playing, and changes to the one pressed', () => {
		const { cell } = draw();
		cell.plan = SIZES as never;
		const change = vi.fn();
		cell.changeQuality = change;
		flushSync();
		press(ACTS.quality);
		expect(control('Original (4K)').getAttribute('aria-pressed')).toBe('true');
		press('720p');
		expect(change).toHaveBeenCalledWith(SIZES.qualities[1]);

		press(ACTS.stats);
		expect(cell.factsOpen).toBe(true);
		expect(cell.qualityOpen).toBe(false);
		press(ACTS.stats);
		expect(cell.factsOpen).toBe(false);
	});

	it('takes how long a file is held, and zero for no timer', () => {
		const { cell } = draw();
		press('How long cell 1 shows a file');
		const box = host.querySelector<HTMLInputElement>('.cell-settings input')!;
		const type = (value: string) => {
			box.focus();
			box.value = value;
			box.dispatchEvent(new Event('input', { bubbles: true }));
			box.blur();
			box.dispatchEvent(new Event('change', { bubbles: true }));
			flushSync();
		};
		type('30');
		expect(cell.timerSeconds).toBe(30);
		type('0');
		expect(cell.timerSeconds).toBeNull();
		press('How long cell 1 shows a file');
		expect(host.querySelector('.cell-settings')).toBeNull();
	});
});

describe('the ways out', () => {
	it('sends the wall to the corner, and fills or leaves the window', () => {
		draw();
		press(ACTS.miniPlayer);
		expect(mocks.corner).toHaveBeenCalledTimes(1);
		const toggle = vi.spyOn(stage, 'toggle').mockImplementation(() => undefined as never);
		press(stage.filling ? ACTS.leaveFullScreen : ACTS.fullScreen);
		expect(toggle).toHaveBeenCalledTimes(1);
	});
});
