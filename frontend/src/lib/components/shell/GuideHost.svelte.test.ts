// SPDX-License-Identifier: AGPL-3.0-or-later
/* A tip never draws over an open dialog, and is back where it was when the dialog closes. */
import { afterEach, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, tick, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({ seenFor: vi.fn(async () => 'seen'), markSeen: vi.fn() }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), pushState: vi.fn(), replaceState: vi.fn() }));
vi.mock('$lib/shell/interface-state.svelte', async (original) => ({
	...(await original<Record<string, unknown>>()),
	...mocks
}));

import Modal from '$lib/components/common/Modal.svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import { dialogs } from '$lib/tips/dialogs.svelte';
import { guide } from '$lib/tips/guide.svelte';
import GuideHost from './GuideHost.svelte';

let drawn: Record<string, unknown>[] = [];

afterEach(() => {
	guide.end();
	for (const one of drawn) void unmount(one);
	drawn = [];
	document.body.innerHTML = '';
});

const step = () => document.querySelector('[data-guide-step]');
async function settle(): Promise<void> {
	for (let turn = 0; turn < 4; turn++) {
		await tick();
		flushSync();
	}
}

it('stands aside while a dialog is open, keeps its step, and Escape there leaves the tour', async () => {
	const search = document.body.appendChild(document.createElement('div'));
	search.setAttribute('data-tip', 'search');
	const sheet = reactiveProps({
		open: false,
		title: 'Ask for a swap?',
		children: createRawSnippet(() => ({ render: () => '<p>words</p>' }))
	});
	drawn.push(mount(GuideHost, { target: document.body }));
	drawn.push(mount(Modal as never, { target: document.body, props: sheet as never }));
	guide.start('tour.guest');
	await settle();
	expect(step()).not.toBeNull();
	expect(search.hasAttribute('data-tip-ring')).toBe(true);

	(sheet as { open: boolean }).open = true;
	await settle();
	expect(document.querySelector('.sheet')).not.toBeNull();
	expect(step()).toBeNull();
	expect(search.hasAttribute('data-tip-ring')).toBe(false);
	window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
	expect(guide.tour).toBe('tour.guest');

	/* The Escape that closes the dialog reaches the window after the step is drawn again. */
	const closing = new KeyboardEvent('keydown', { key: 'Escape' });
	await new Promise((done) => setTimeout(done, 5));
	(sheet as { open: boolean }).open = false;
	await vi.waitFor(() => {
		flushSync();
		expect(step()).not.toBeNull();
	});
	expect(guide.at).toBe(0);
	window.dispatchEvent(closing);
	expect(guide.tour).toBe('tour.guest');
	window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
	expect(guide.tour).toBeNull();
});

it('is covered by every dialog but the one its control stands in', () => {
	const sheet = document.createElement('div');
	const within = sheet.appendChild(document.createElement('button'));
	const close = dialogs.opened(sheet);
	expect(dialogs.cover(within)).toBe(false);
	expect(dialogs.cover(document.body)).toBe(true);
	expect(dialogs.cover(null)).toBe(true);
	const closeOver = dialogs.opened(document.createElement('div'));
	expect(dialogs.cover(within)).toBe(true);
	closeOver();
	close();
	expect(dialogs.cover(null)).toBe(false);
});

it('is drawn over the newest sheet when its control stands there, whatever is open under it', () => {
	const [drawer, sheet] = [document.createElement('aside'), document.createElement('div')];
	const inDrawer = drawer.appendChild(document.createElement('button'));
	const inSheet = sheet.appendChild(document.createElement('button'));
	const closeDrawer = dialogs.drawerOpened(drawer);
	expect(dialogs.cover(inDrawer)).toBe(false);
	expect(dialogs.cover(document.body)).toBe(true);
	expect(dialogs.open, 'a drawer took the keys of the page').toBe(false);
	const closeSheet = dialogs.opened(sheet);
	expect(dialogs.cover(inSheet)).toBe(false);
	expect(dialogs.cover(inDrawer)).toBe(true);
	expect(dialogs.open).toBe(true);
	closeDrawer();
	expect(dialogs.cover(inSheet)).toBe(false);
	closeSheet();
	expect(dialogs.cover(null)).toBe(false);
});

it('stands beside its control again once an animation has moved it', async () => {
	const search = document.body.appendChild(document.createElement('div'));
	search.setAttribute('data-tip', 'search');
	let top = 300;
	search.getBoundingClientRect = () => new DOMRect(200, top, 100, 40);
	drawn.push(mount(GuideHost, { target: document.body }));
	guide.start('tour.guest');
	await settle();
	const card = () => document.querySelector<HTMLElement>('.card.step')!.style.top;
	const before = parseFloat(card());

	for (const [event, at] of [
		['transitionend', 200],
		['animationend', 100]
	] as const) {
		top = at;
		search.dispatchEvent(new Event(event, { bubbles: true }));
		flushSync();
		expect(parseFloat(card()), event).toBe(before - (300 - at));
	}
});
