import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import Page from './+page.svelte';

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	host?.remove();
	delete window.sift;
});

function render(): HTMLElement {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(Page, { target: host });
	flushSync();
	return host;
}

function card(where: HTMLElement, label: string): HTMLButtonElement | undefined {
	return [...where.querySelectorAll('button')].find((one) =>
		one.querySelector('.name')?.textContent?.trim().startsWith(label)
	) as HTMLButtonElement | undefined;
}

function inTheApp(chooseMode = vi.fn().mockResolvedValue({ ok: true, refusal: null })) {
	window.sift = { chooseMode };
	return chooseMode;
}

describe('in a browser', () => {
	it('explains rather than offering choices nothing could act on', () => {
		const where = render();

		expect(card(where, 'This device')).toBeUndefined();
		expect(where.querySelector('h1')?.textContent).toContain('Sift app');
	});
});

describe('in the desktop app', () => {
	it('offers the two ways to run, by the names they are called', () => {
		inTheApp();
		const where = render();

		expect(card(where, 'This device')).toBeDefined();
		expect(card(where, 'Another device')).toBeDefined();
	});

	it('and says what each one means rather than only naming it', () => {
		inTheApp();
		const where = render();

		expect(card(where, 'This device')?.textContent).toContain(
			'if your photos and videos are on this device'
		);
		expect(card(where, 'Another device')?.textContent).toContain('already running Sift');
	});

	it('tells the shell which was chosen', async () => {
		const chooseMode = inTheApp();
		const where = render();

		card(where, 'Another device')?.click();

		await vi.waitFor(() => expect(chooseMode).toHaveBeenCalledWith('client'));
	});

	it('and marks running the library here as the one most people want', () => {
		inTheApp();
		const where = render();

		expect(card(where, 'This device')?.textContent).toContain('most common');
	});

	it('shows the shell own words when an answer will not take', async () => {
		const chooseMode = inTheApp(
			vi.fn().mockResolvedValue({ ok: false, refusal: 'That could not be saved.' })
		);
		const where = render();

		card(where, 'This device')?.click();

		await vi.waitFor(() => expect(where.textContent).toContain('That could not be saved.'));
		expect(chooseMode).toHaveBeenCalled();
	});

	it('and a second press while the first is in flight is ignored', async () => {
		let settle: (value: { ok: boolean; refusal: string | null }) => void = () => {};
		const chooseMode = vi.fn(
			() => new Promise<{ ok: boolean; refusal: string | null }>((done) => (settle = done))
		);
		window.sift = { chooseMode };
		const where = render();

		card(where, 'This device')?.click();
		flushSync();
		card(where, 'Another device')?.click();

		expect(chooseMode).toHaveBeenCalledTimes(1);
		settle({ ok: true, refusal: null });
	});
});
