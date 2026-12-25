// SPDX-License-Identifier: AGPL-3.0-or-later
/* Which step a tour is on, as its card counts them. */
import { afterEach, expect, it, vi } from 'vitest';
import { anchorOf, guide } from './guide.svelte';

vi.mock('$lib/shell/interface-state.svelte', () => ({ seenFor: vi.fn(), markSeen: vi.fn() }));

afterEach(() => {
	guide.end();
	document.body.replaceChildren();
});

it('counts from the first step on this screen, and starts over with the next tour', () => {
	for (const name of ['search', 'preview']) {
		const control = document.createElement('button');
		control.dataset.tip = name;
		document.body.append(control);
	}
	expect(guide.at).toBe(0);
	guide.start('tour.guest');
	expect([guide.at, guide.count]).toEqual([0, 2]);
	guide.next();
	expect([guide.at, guide.step?.at]).toEqual([1, 'preview']);
	guide.end();
	guide.start('tour.guest');
	expect([guide.at, guide.step?.at]).toEqual([0, 'search']);
});

it('points at the control that shows, before one drawn hidden', () => {
	const [hidden, shown] = [false, true].map((visible) => {
		const control = document.createElement('button');
		control.dataset.tip = 'search';
		control.checkVisibility = () => visible;
		document.body.append(control);
		return control;
	});
	const step = { at: 'search' } as Parameters<typeof anchorOf>[0];
	expect(anchorOf(step)).toBe(shown);
	shown.remove();
	expect(anchorOf(step)).toBe(hidden);
	hidden.remove();
	expect(anchorOf(step)).toBeNull();
});
