/* The bar told that the pointer is on it, on its sound and on its transport. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import PlayerBar from './PlayerBar.svelte';
import PlayerBarMenuProbe from './PlayerBarMenuProbe.test.svelte';

let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
});

const said: string[] = [];
const handlers = () => {
	said.length = 0;
	return { onhold: () => said.push('hold'), onrelease: () => said.push('release') };
};

function draw(over: object = {}) {
	drawn = mount(PlayerBar, {
		target: document.body.appendChild(document.createElement('div')),
		props: {
			position: 0,
			duration: 30,
			onseek: () => {},
			playing: false,
			onplay: () => {},
			muted: false,
			volume: 40,
			onmute: () => {},
			onvolume: () => {},
			...handlers(),
			...over
		}
	}) as Record<string, unknown>;
	flushSync();
}

const at = (selector: string) => document.querySelector<HTMLElement>(selector)!;
const point = (selector: string, event: string, bubbles = false) =>
	at(selector).dispatchEvent(new PointerEvent(event, { bubbles }));

describe('the pointer', () => {
	it('holds the bar on arriving and lets it go on leaving', () => {
		draw();

		point('.player-bar', 'pointerenter');
		expect(said).toEqual(['hold']);
		point('.player-bar', 'pointerleave');
		expect(said).toEqual(['hold', 'release']);
	});

	it('holds it on the sound too, whose level stands out over the bar', () => {
		draw();

		point('.volume', 'pointerenter');
		expect(said).toEqual(['hold']);
		said.length = 0;
		point('.volume', 'pointermove', true);
		// Once from the sound and once from the bar it stands in.
		expect(said).toEqual(['hold', 'hold']);
	});

	it('back on the bar from a menu of its own leaves the bar to say when it goes', async () => {
		drawn = mount(PlayerBarMenuProbe, {
			target: document.body.appendChild(document.createElement('div')),
			props: handlers()
		}) as Record<string, unknown>;
		flushSync();
		at('[aria-label="More controls"]').click();
		flushSync();
		at('.tray [aria-haspopup]').focus();
		at('.tray [aria-haspopup]').dispatchEvent(
			new KeyboardEvent('keydown', { key: 'Enter', bubbles: true })
		);
		await vi.waitFor(() => {
			flushSync();
			expect(at('[role="menu"]')).toBeTruthy();
		});
		await tick();
		point('[role="menu"]', 'pointermove', true);
		point('.player-bar .row', 'pointermove', true);
		said.length = 0;

		document.body.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));

		expect(said).toEqual([]);
	});
});

describe('the transport', () => {
	const play = () => at('[aria-label="Play"]');

	it('says it is aimed at under the pointer and under the keyboard, and when it no longer is', () => {
		const aimed: boolean[] = [];
		draw({ onaim: (on: boolean) => aimed.push(on) });

		play().dispatchEvent(new MouseEvent('mouseenter'));
		play().dispatchEvent(new MouseEvent('mouseleave'));
		play().dispatchEvent(new FocusEvent('focus'));
		play().dispatchEvent(new FocusEvent('blur'));

		expect(aimed).toEqual([true, false, true, false]);
	});
});
