// SPDX-License-Identifier: AGPL-3.0-or-later
/* On a phone a tip keeps under the top bar's foot, whichever side of its control it takes. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import { phoneWidth } from './phone-width.svelte';
import TipCard from './TipCard.svelte';

const BAR = 56;
/* Room above the control for the card only if it may stand over the bar, and none below. */
const CONTROL = new DOMRect(20, 230, 48, 500);
const CARD = new DOMRect(0, 0, 300, 200);

let drawn: Record<string, unknown> | undefined;
let anchor: HTMLElement;

beforeEach(() => {
	vi.stubGlobal('innerHeight', 800);
	vi.stubGlobal('innerWidth', 400);
	anchor = document.body.appendChild(document.createElement('button'));
	vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
		this: HTMLElement
	) {
		if (this.matches('.topbar')) return new DOMRect(0, 0, 400, BAR);
		return this === anchor ? CONTROL : CARD;
	});
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = undefined;
	phoneWidth.yes = false;
	vi.unstubAllGlobals();
	vi.restoreAllMocks();
	document.body.innerHTML = '';
});

function top(): number {
	drawn = mount(TipCard, {
		target: document.body,
		props: {
			anchor,
			role: 'dialog',
			kind: 'step',
			children: createRawSnippet(() => ({ render: () => '<p>A step</p>' }))
		}
	}) as Record<string, unknown>;
	flushSync();
	return Number.parseFloat(document.querySelector<HTMLElement>('.card')!.style.top);
}

it('stands clear of the bar on a phone', () => {
	document.body.appendChild(document.createElement('header')).className = 'topbar';
	phoneWidth.yes = true;
	expect(top()).toBeGreaterThanOrEqual(BAR);
});

it('has the whole window on a phone screen with no bar', () => {
	phoneWidth.yes = true;
	expect(top()).toBe(22);
});

it('takes the room over the bar on a wide window, as it always has', () => {
	document.body.appendChild(document.createElement('header')).className = 'topbar';
	expect(top()).toBe(22);
});
