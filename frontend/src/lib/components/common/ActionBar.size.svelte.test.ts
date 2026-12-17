/*
 * The size beside the count: quieter than it, outside the live region so a change is announced
 * once, and an older pick's size never shown beside a newer count, while still holding its room.
 */
import { afterEach, describe, expect, it } from 'vitest';
import { createRawSnippet, flushSync, mount, unmount } from 'svelte';

import ActionBar from './ActionBar.svelte';

let instance: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
});

const actions = createRawSnippet(() => ({ render: () => '<button type="button">Play</button>' }));

let props = $state<{ count: number; size?: number; sizing?: boolean }>({ count: 12 });

function drawBar(start: { count: number; size?: number; sizing?: boolean }): HTMLElement {
	props = start;
	const host = document.createElement('div');
	document.body.append(host);
	instance = mount(ActionBar, {
		target: host,
		props: {
			get count() {
				return props.count;
			},
			get size() {
				return props.size;
			},
			get sizing() {
				return props.sizing;
			},
			noun: 'file',
			onclear: () => {},
			actions
		}
	});
	flushSync();
	return host.querySelector<HTMLElement>('[role="region"][aria-label="Selection"]')!;
}

describe('the size of what is selected', () => {
	it('follows the count, outside the polite announcement', () => {
		const bar = drawBar({ count: 12, size: 3_400_000_000 });

		const live = bar.querySelector('[aria-live="polite"]')!;
		expect(live.textContent).toBe('12 files selected');
		const size = bar.querySelector('.size')!;
		expect(size.textContent).toMatch(/^ \u00b7 3\.\d GB$/);
		expect(live.contains(size)).toBe(false);
	});

	it('draws nothing while the size is unknown', () => {
		const bar = drawBar({ count: 12 });

		expect(bar.querySelector('.size')).toBeNull();
	});

	it('keeps the last size unseen while a newer one is asked, then shows the new one', () => {
		const bar = drawBar({ count: 12, size: 2_000_000 });
		props = { count: 13, size: 2_000_000, sizing: true };
		flushSync();

		const held = bar.querySelector('.size')!;
		expect(held.classList.contains('stale'), 'the old size beside the new count').toBe(true);
		expect(bar.querySelector('[aria-live="polite"]')!.textContent).toBe('13 files selected');

		props = { count: 13, size: 5_000_000, sizing: false };
		flushSync();
		const shown = bar.querySelector('.size')!;
		expect(shown.classList.contains('stale')).toBe(false);
		expect(shown.textContent).toMatch(/5(\.0)? MB$/);
	});

	it('goes when the newer answer has no size, rather than keeping the old one', () => {
		const bar = drawBar({ count: 12, size: 2_000_000 });
		props = { count: 13, sizing: true };
		flushSync();
		props = { count: 13, sizing: false };
		flushSync();

		expect(bar.querySelector('.size')).toBeNull();
	});
});
