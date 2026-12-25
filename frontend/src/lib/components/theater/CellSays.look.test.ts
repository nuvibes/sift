/* What a cell draws over a file it can't reach: a tile's mark and words, never a playback fault. */

import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { GONE_SAYS } from '$lib/grid/tile-marks.svelte';
import { Wall } from '$lib/theater/wall.svelte';
import CellSays from './CellSays.svelte';

let host: HTMLElement;
let running: ReturnType<typeof mount>;
let wall: Wall;

beforeEach(() => {
	wall = new Wall();
	host = document.createElement('div');
	document.body.append(host);
	running = mount(CellSays, {
		target: host,
		props: {
			wall,
			cell: wall.all[0],
			number: 1,
			onchoose: vi.fn(),
			onpress: vi.fn(),
			onpressTwice: vi.fn()
		}
	});
});

afterEach(() => {
	void unmount(running);
	host.remove();
});

const says = (state: string, unreachable: boolean): string => {
	wall.all[0].state = state as never;
	wall.all[0].unreachable = unreachable;
	flushSync();
	return host.textContent?.replace(/\s+/g, ' ').trim() ?? '';
};

it('wears the mark and the words of a tile for a file moved away', () => {
	expect(says('failed', true)).toContain(GONE_SAYS);
	expect(host.querySelectorAll('.icon')).toHaveLength(1);

	expect(says('failed', false)).toBe("Sift couldn't play this file.");
	expect(host.querySelector('.icon')).toBeNull();
});

it('says why the server refused its filters, not that nothing matches them', () => {
	const reason = 'This search has more than 3 filters, so remove some filters to search again.';
	wall.all[0].source = 'tags:beach';
	expect(says('nothing_here', false)).toBe("No files match this cell's filters.");
	wall.all[0].refusal = reason;
	expect(says('nothing_here', false)).toBe(reason);
	expect(says('stopped', false)).toBe('Stopped at the end.');
});

it('says a round it could reach nothing of is out of reach, not at its end', () => {
	const drive =
		"Sift can't reach the files this cell found. The files may have been moved, or their drive may not be connected.";
	expect(says('stopped', true)).toBe(drive);
	expect(says('nothing_here', true)).toBe(drive);
	expect(says('stopped', false)).toBe('Stopped at the end.');
});
