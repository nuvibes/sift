/* A wall opened with nothing chosen: one sentence and its starts, a start with nothing to offer
   absent rather than greyed, and each start doing what it says. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(async () => ({ items: [], total: 0 })), post: vi.fn(async () => ({})) }
}));

import TheaterStart, { START_WORDS, selectedWords } from './TheaterStart.svelte';
import { showing, Wall } from '$lib/theater/wall.svelte';
import { handedFiles, handedLoops } from '$lib/theater/plays';
import { presets } from '$lib/theater/presets.svelte';
import { screenBar } from '$lib/components/shell/screen-bar.svelte';
import { words } from '$lib/design/testing.svelte';

let host: HTMLElement | undefined;
let running: Record<string, unknown> | undefined;

function draw(wall = new Wall()): { wall: Wall; host: HTMLElement } {
	host = document.createElement('div');
	document.body.append(host);
	running = mount(TheaterStart, { target: host, props: { wall } });
	flushSync();
	return { wall, host };
}

function starts(): string[] {
	return [...(host?.querySelectorAll('button') ?? [])].map((one) => words(one));
}

function press(name: string): void {
	[...(host?.querySelectorAll('button') ?? [])].find((one) => words(one) === name)?.click();
	flushSync();
}

beforeEach(() => {
	presets.loaded = true;
	presets.items = [];
	showing.handed = null;
});

afterEach(() => {
	if (running) void unmount(running);
	running = undefined;
	host?.remove();
	showing.handed = null;
	presets.items = [];
	vi.restoreAllMocks();
});

describe('the wall waiting for its start', () => {
	it('says one sentence and offers only the random start when there is nothing else', () => {
		draw();
		expect(host?.querySelector('p')?.textContent).toBe(START_WORDS);
		expect(starts()).toEqual(['Play random files']);
	});

	it('offers the files handed to it, counted, only when there are some', () => {
		showing.handed = handedFiles(Array.from({ length: 12 }, (_, at) => `f${at}`));
		draw();
		expect(starts()).toEqual(['Play random files', 'Play the 12 files you selected']);
		expect(selectedWords(1)).toBe('Play the file you selected');
	});

	it('names one handed Loop as a Loop', () => {
		showing.handed = handedLoops(['l1']);
		draw();
		expect(starts()).toEqual(['Play random files', 'Play the Loop you selected']);
	});

	it('offers a Saved Layout only when there is one', () => {
		presets.items = [{ id: 'p1', name: 'Evening' } as (typeof presets.items)[number]];
		draw();
		expect(starts()).toContain('Open a Saved Layout');
	});

	it('draws at random on its first start', () => {
		const wall = new Wall();
		const drawn = vi.spyOn(wall, 'drawAtRandom').mockResolvedValue();
		draw(wall);
		press('Play random files');
		expect(drawn).toHaveBeenCalledTimes(1);
	});

	it('plays the handed files in their order', () => {
		showing.handed = handedFiles(['a', 'b', 'c']);
		const wall = new Wall();
		const played = vi.spyOn(wall, 'playList').mockImplementation(() => {});
		draw(wall);
		press('Play the 3 files you selected');
		expect(played).toHaveBeenCalledWith(handedFiles(['a', 'b', 'c']));
	});

	it('opens the Saved Layouts panel for a layout', () => {
		presets.items = [{ id: 'p1', name: 'Evening' } as (typeof presets.items)[number]];
		const shown = vi.spyOn(screenBar, 'show');
		draw();
		press('Open a Saved Layout');
		expect(shown).toHaveBeenCalledWith('presets');
	});
});
