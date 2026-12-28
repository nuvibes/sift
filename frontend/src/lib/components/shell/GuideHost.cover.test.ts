/* A tour on the screen: who is offered it, what it points at, and how it is walked. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { reactiveProps } from '$lib/design/testing.svelte';

/** What the page holds open over itself. */
type Over = { asset?: string; settings?: string };

interface Viewer {
	role: 'admin' | 'guest';
	locked?: boolean;
}

const at = vi.hoisted(() => ({
	page: { url: new URL('http://localhost/browse'), state: {} as Over },
	session: { viewer: null as Viewer | null },
	seen: new Map<string, string>()
}));

vi.mock('$app/state', () => ({
	get page() {
		return at.page;
	},
	navigating: { to: null }
}));
vi.mock('$lib/shell/session.svelte', () => ({
	get session() {
		return at.session;
	}
}));
vi.mock('$lib/shell/interface-state.svelte', () => ({
	seenFor: async (tip: string) => at.seen.get(tip) || null,
	markSeen: (tip: string, occasion: string) => at.seen.set(tip, occasion)
}));

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import GuideHost from './GuideHost.svelte';
import { guide } from '$lib/tips/guide.svelte';

let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	guide.end();
	at.seen.clear();
	for (const name of ['search', 'filter', 'preview']) {
		const control = document.createElement('button');
		control.dataset.tip = name;
		document.body.append(control);
	}
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	guide.end();
	phoneWidth.yes = false;
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
	flushSync();
}

async function show(viewer: Viewer | null, path = '/browse'): Promise<void> {
	at.page = reactiveProps({ url: new URL(path, 'http://localhost'), state: {} });
	at.session = reactiveProps({ viewer });
	drawn = mount(GuideHost, { target: document.body }) as Record<string, unknown>;
	flushSync();
	await settle();
}

const step = () => document.querySelector<HTMLElement>('[data-guide-step]');
const heading = () => step()?.querySelector('.title')?.textContent;
const ringed = () =>
	[...document.querySelectorAll<HTMLElement>('[data-tip-ring]')].map((one) => one.dataset.tip);

function press(label: string): void {
	const found = [...(step()?.querySelectorAll('button') ?? [])].find(
		(one) => one.textContent?.trim() === label
	);
	if (!found) throw new Error(`no ${label} on the step`);
	found.click();
	flushSync();
}

describe('who is offered a tour', () => {
	it('is a guest where the tour starts', async () => {
		await show({ role: 'guest' });
		expect(heading()).toBe('Search');
		expect(step()?.querySelector('p')?.textContent).toBe(
			'Type a name, a tag or what you remember of a file to find it.'
		);
		expect(step()?.querySelector('[role="img"]')?.getAttribute('aria-label')).toBe('Step 1 of 3');
	});

	it.each<[string, Viewer | null, string]>([
		['an admin, whose tours their own pages offer', { role: 'admin' }, '/browse'],
		['a guest on another page', { role: 'guest' }, '/people'],
		['somebody still locked out', { role: 'guest', locked: true }, '/browse'],
		['nobody signed in', null, '/browse']
	])('is not %s', async (_, viewer, path) => {
		await show(viewer, path);
		expect(step()).toBeNull();
		expect(ringed()).toEqual([]);
	});

	it('is a guest who comes to the page later, or signs in on it', async () => {
		await show(null, '/people');
		at.session.viewer = { role: 'guest' };
		await settle();
		expect(step()).toBeNull();
		at.page.url = new URL('http://localhost/browse');
		flushSync();
		await settle();
		expect(heading()).toBe('Search');
	});

	it('is nobody who has already seen it', async () => {
		at.seen.set('tour.guest', 'seen');
		await show({ role: 'guest' });
		expect(step()).toBeNull();
	});
});

describe('walking a tour', () => {
	it('rings the control each step means, and no other, forwards and back', async () => {
		await show({ role: 'guest' });
		expect(ringed()).toEqual(['search']);
		press('Next');
		expect(heading()).toBe('Filter, and save the filter');
		expect(ringed()).toEqual(['filter']);
		press('Back');
		expect(heading()).toBe('Search');
		expect(ringed()).toEqual(['search']);
	});

	it('is over once Done is pressed on the last step', async () => {
		await show({ role: 'guest' });
		press('Next');
		press('Next');
		press('Done');
		expect(step()).toBeNull();
		expect(ringed()).toEqual([]);
		expect(at.seen.get('tour.guest')).toBe('seen');
	});

	it('is over for good when it is dismissed part of the way', async () => {
		await show({ role: 'guest' });
		press('Dismiss');
		expect(step()).toBeNull();
		expect(ringed()).toEqual([]);
		expect(at.seen.get('tour.guest')).toBe('seen');
	});

	it.each<[string, Over]>([
		['a file', { asset: 'f1' }],
		['Settings', { settings: 'general' }]
	])(
		'stands aside while %s is open over the page, and is at the same step after',
		async (_, over) => {
			await show({ role: 'guest' });
			press('Next');
			at.page.state = over;
			flushSync();
			expect(step()).toBeNull();
			expect(ringed()).toEqual([]);
			expect(at.seen.size, 'standing aside ended the tour').toBe(0);

			at.page.state = {};
			flushSync();
			expect(heading()).toBe('Filter, and save the filter');
			expect(ringed()).toEqual(['filter']);
		}
	);

	it('takes its ring with it when the layout goes', async () => {
		await show({ role: 'guest' });
		unmount(drawn!, { outro: false });
		drawn = null;
		flushSync();
		expect(ringed()).toEqual([]);
	});
});

describe('a tap beside the step', () => {
	const pointer = (on: Element, type: string) =>
		on.dispatchEvent(new PointerEvent(type, { bubbles: true }));
	function tap(on: Element, lift = 'pointerup'): void {
		pointer(on, 'pointerdown');
		pointer(on, lift);
		flushSync();
	}

	it('ends the tour on a phone, and one on the card does not', async () => {
		phoneWidth.yes = true;
		await show({ role: 'guest' });
		tap(step()!);
		expect(step()).not.toBeNull();
		tap(document.body);
		expect(step()).toBeNull();
		expect(at.seen.get('tour.guest')).toBe('seen');
	});

	it('leaves the tour standing where it became a scroll, or began before the step', async () => {
		phoneWidth.yes = true;
		await show({ role: 'guest' });
		tap(document.body, 'pointercancel');
		pointer(document.body, 'pointerup');
		flushSync();
		expect(step()).not.toBeNull();
	});

	it('leaves the tour standing on a wide window', async () => {
		await show({ role: 'guest' });
		tap(document.body);
		expect(step()).not.toBeNull();
	});
});
