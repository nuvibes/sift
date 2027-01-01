import { flushSync, mount, unmount } from 'svelte';
import { afterEach, describe, expect, it, vi } from 'vitest';

import Probe from './LinkPreviewProbe.test.svelte';

let instance: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
	Object.defineProperty(document, 'fullscreenElement', { value: null, configurable: true });
});

function put(): HTMLElement {
	const host = document.createElement('div');
	document.body.appendChild(host);
	instance = mount(Probe, { target: host });
	flushSync();
	return host;
}

function link(): HTMLAnchorElement {
	const found = document.querySelector('a.who');
	if (!(found instanceof HTMLAnchorElement)) throw new Error('the trigger is not there');
	return found;
}

async function hover(): Promise<void> {
	link().dispatchEvent(new MouseEvent('pointerenter', { bubbles: false }));
	await vi.waitFor(() => {
		flushSync();
		if (!document.querySelector('.preview')) throw new Error('no card yet');
	});
}

describe('the card on a hovered link', () => {
	it('leaves the trigger as the element the caller wrote', () => {
		put();

		expect(link().getAttribute('href')).toBe('/people/example');
		expect(link().className).toContain('who');
		expect(link().hasAttribute('data-link-preview-trigger')).toBe(true);
	});

	it('does not draw the card until the link is hovered', () => {
		put();

		expect(document.querySelector('.preview')).toBeNull();
	});

	it('draws the card on the shared floating surface, portalled out of its caller', async () => {
		const host = put();
		await hover();

		const card = document.querySelector('.preview');
		if (!(card instanceof HTMLElement)) throw new Error('there is no card');
		expect(card.textContent).toContain('Four files');
		expect(host.contains(card)).toBe(false);
		expect(document.body.contains(card)).toBe(true);
	});

	it('tells a caller when it opens, so the caller can fetch what goes in it', async () => {
		const told = vi.fn();
		const host = document.createElement('div');
		document.body.appendChild(host);
		instance = mount(Probe, { target: host, props: { onOpenChange: told } });
		flushSync();

		await hover();

		expect(told).toHaveBeenCalledWith(true);
	});

	it('keeps the card on the page while it is leaving, so it can be seen going', async () => {
		put();
		await hover();

		link().dispatchEvent(new MouseEvent('pointerleave', { bubbles: false }));
		flushSync();

		expect(document.querySelector('.preview')).not.toBeNull();
	});

	it('leaves the link a link, and says nothing of a card only the pointer opens', () => {
		put();
		const said = ['role', 'aria-haspopup', 'aria-expanded'];
		expect(said.filter((one) => link().hasAttribute(one))).toEqual([]);
	});

	it('draws the card INSIDE a screen that is filling the window', async () => {
		const filled = document.createElement('div');
		document.body.appendChild(filled);
		Object.defineProperty(document, 'fullscreenElement', { value: filled, configurable: true });

		put();
		await hover();

		const card = document.querySelector('.preview');
		if (!(card instanceof HTMLElement)) throw new Error('there is no card');
		expect(filled.contains(card)).toBe(true);
	});
});
