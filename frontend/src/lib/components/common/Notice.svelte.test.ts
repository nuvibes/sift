import { flushSync, mount, unmount } from 'svelte';
import { afterEach, expect, it, vi } from 'vitest';

import Notice from './Notice.svelte';

let mounted: Record<string, unknown> | undefined;

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = undefined;
	document.body.innerHTML = '';
});

function draw(anchor: HTMLElement | null = null) {
	const onaction = vi.fn();
	const onclose = vi.fn();
	mounted = mount(Notice, {
		target: document.body,
		props: {
			badge: 'Needs a tunnel',
			tone: 'off',
			sentence: "A swap goes through a tunnel, and you haven't added a tunnel yet.",
			action: 'Open Sites and Tunnels settings',
			onaction,
			onclose,
			anchor
		}
	}) as Record<string, unknown>;
	flushSync();
	const card = document.querySelector<HTMLElement>('[role="status"]');
	if (!card) throw new Error('no notice drawn');
	return { card, onaction, onclose };
}

it('beside a control it is a polite status named by its one sentence, with one action and Not now', () => {
	const { card } = draw(document.body.appendChild(document.createElement('button')));
	expect(card.getAttribute('aria-live')).toBe('polite');
	expect(document.getElementById(card.getAttribute('aria-labelledby') ?? '')?.textContent).toBe(
		"A swap goes through a tunnel, and you haven't added a tunnel yet."
	);
	const presses = [...card.querySelectorAll('button')].map((one) => one.textContent?.trim());
	expect(presses).toEqual(['Not now', 'Open Sites and Tunnels settings']);
});

it('is a line of the page itself when it points at nothing, never a card floating over it', () => {
	const { card } = draw();
	expect(document.querySelector('.card')).toBeNull();
	expect(card.classList.contains('banner')).toBe(true);
	expect(card.textContent).toContain('Needs a tunnel');
	expect(card.textContent).toContain('A swap goes through a tunnel');
	const presses = [...card.querySelectorAll('button')].map((one) => one.textContent?.trim());
	expect(presses).toEqual(['Not now', 'Open Sites and Tunnels settings']);
});

it('points at its control from a side when it has one', () => {
	const control = document.createElement('button');
	document.body.append(control);
	control.getBoundingClientRect = () => new DOMRect(300, 0, 40, 20);
	const { card } = draw(control);
	expect(card.dataset.tipSide).toBe('bottom');
});

it('is closed by Escape and by Not now, and its action presses once', () => {
	const { card, onaction, onclose } = draw();
	window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
	expect(onclose).toHaveBeenCalledTimes(1);
	(card.querySelectorAll('button')[0] as HTMLButtonElement).click();
	expect(onclose).toHaveBeenCalledTimes(2);
	(card.querySelectorAll('button')[1] as HTMLButtonElement).click();
	expect(onaction).toHaveBeenCalledOnce();
});
