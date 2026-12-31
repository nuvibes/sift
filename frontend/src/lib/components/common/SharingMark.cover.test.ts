/* What each mark on a thing says, to somebody pointing at it and to a screen reader. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

import { words } from '$lib/design/testing.svelte';
import SharingMark from './SharingMark.svelte';

let drawn: Record<string, unknown> | null = null;

beforeEach(() => vi.useFakeTimers());

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	vi.useRealTimers();
	document.body.innerHTML = '';
});

function draw(props: ComponentProps<typeof SharingMark>): HTMLElement[] {
	drawn = mount(SharingMark, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
	return [...document.querySelectorAll<HTMLElement>('.marks .mark')];
}

/** Points at a mark and reads what comes up beside it. */
function saidOf(mark: HTMLElement): string {
	mark.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, pointerType: 'mouse' }));
	vi.advanceTimersByTime(2000);
	flushSync();
	return words(document.querySelector('[role="tooltip"]'));
}

const named = (mark: HTMLElement) =>
	(
		mark.getAttribute('aria-label') ??
		mark.querySelector('[aria-label]')?.getAttribute('aria-label')
	)
		?.split(':')[0]
		.trim();

describe('a mark pointed at', () => {
	it.each<[string, ComponentProps<typeof SharingMark>, string, string]>([
		['shared', { shared: true, onopen: () => {} }, 'Shared:', 'guests you chose can see this item'],
		[
			'shared with nobody who can sign in',
			{ shared: true, guests_off: true, onopen: () => {} },
			'Shared:',
			'Everyone you shared this item with has sign-in turned off'
		],
		[
			'restricted',
			{ restricted: true, onopen: () => {} },
			'Restricted:',
			'guests you chose can never see this item'
		],
		[
			'both',
			{ shared: true, restricted: true, onopen: () => {} },
			'Shared and restricted:',
			'shared with some guests and restricted from others'
		],
		[
			'hidden',
			{ hidden: true },
			'Hidden:',
			'only visible to you after you unlock Hidden with your PIN'
		],
		[
			'kept local',
			{ refused: 'local' },
			'Kept local:',
			"Sift doesn't look up anything inside on a stash-box, and you can't add it to a Swap"
		],
		[
			'kept out of Swaps',
			{ refused: 'swap' },
			'Kept out of Swaps:',
			"You can't add anything inside to a Swap"
		]
	])('says what %s means', (_, props, lead, rest) => {
		const [mark, ...others] = draw(props);
		expect(others).toEqual([]);
		const said = saidOf(mark);
		expect(said.startsWith(lead)).toBe(true);
		expect(said).toContain(rest);
	});

	it('wears the colour of being kept from somebody only where it is', () => {
		const [mark] = draw({ restricted: true, onopen: () => {} });
		expect(mark.classList.contains('restricted')).toBe(true);
		expect(mark.classList.contains('both')).toBe(false);
	});
});

describe('a thing kept out of Swaps', () => {
	it.each<['local' | 'swap', string]>([
		['local', 'Kept local'],
		['swap', 'Kept out of Swaps']
	])('%s: is named for a screen reader and is nothing to press', (refused, name) => {
		const [mark] = draw({ refused });
		expect(named(mark)).toBe(name);
		expect(document.querySelector('button')).toBeNull();
	});

	it('wears its mark last, after the others', () => {
		const marks = draw({ shared: true, hidden: true, refused: 'swap' });
		expect(marks.map(named)).toEqual([
			'Shared with guests you chose, set on the item itself',
			'Hidden',
			'Kept out of Swaps'
		]);
	});
});
