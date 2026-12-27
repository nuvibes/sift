/*
 * A press with another way to do it is a split button on the bar: the press does what it always
 * did, and the arrow opens the other way, with whatever its row has to say.
 */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import VerbButtons from './VerbButtons.svelte';
import { barShape, type Verb } from './verbs';

const PICKED = ['f1', 'f2'];
const play = vi.fn();
const theater = vi.fn();
const NOTE = '3 pictures are left out, because Theater plays videos and GIFs only';

const VERBS: Verb[] = [
	{ id: 'play', label: 'Play', icon: 'play_arrow', group: 'open', primary: true, run: play },
	{
		id: 'theater',
		label: 'Open in Theater',
		icon: 'interactive_space',
		group: 'open',
		note: NOTE,
		otherWayTo: 'play',
		run: theater
	}
];

let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	play.mockReset();
	theater.mockReset();
});

afterEach(() => {
	if (drawn) void unmount(drawn, { outro: false });
	drawn = null;
	document.body.innerHTML = '';
});

function draw(verbs: Verb[]): HTMLButtonElement[] {
	const { named } = barShape(verbs, Number.POSITIVE_INFINITY, true);
	drawn = mount(VerbButtons, {
		target: document.body,
		props: { verbs: named, ids: PICKED }
	}) as Record<string, unknown>;
	flushSync();
	return [...document.querySelectorAll('button')];
}

describe('Play and its arrow', () => {
	it('is one control of two presses, and the first still plays what is picked', () => {
		const [lead, arrow, ...more] = draw(VERBS);
		expect(more).toEqual([]);
		expect(words(lead)).toBe('Play');
		expect(arrow.getAttribute('aria-label')).toBe('More ways to play');
		expect(document.querySelector('[role="group"]')?.contains(arrow)).toBe(true);

		lead.click();
		expect(play).toHaveBeenCalledExactlyOnceWith(PICKED);
		expect(theater).not.toHaveBeenCalled();
	});

	it('opens Open in Theater from the arrow, saying what is left out, and playing nothing yet', async () => {
		const [, arrow] = draw(VERBS);
		arrow.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
		const row = await vi.waitFor(() => {
			flushSync();
			const rows = document.querySelectorAll<HTMLElement>('[role="menu"] [role="menuitem"]');
			expect(rows).toHaveLength(1);
			return rows[0];
		});
		expect(words(row)).toContain('Open in Theater');
		expect(row.querySelector('.note')?.textContent).toBe(NOTE);
		expect(play).not.toHaveBeenCalled();

		row.click();
		flushSync();
		expect(theater).toHaveBeenCalledExactlyOnceWith(PICKED);
		expect(play).not.toHaveBeenCalled();
	});

	it('is a plain press where there is no other way to play', () => {
		const presses = draw([VERBS[0]]);
		expect(presses).toHaveLength(1);
		expect(words(presses[0])).toBe('Play');
	});
});
