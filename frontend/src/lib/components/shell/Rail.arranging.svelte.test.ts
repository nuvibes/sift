/*
 * Arranging the rail by hand: the keyboard, the mouse hold, a drag between rows and into the halves,
 * the two ways out of the mode, and a link from another tab dropped on a destination row.
 */

import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Rail from './Rail.svelte';
import { rail } from './rail-state.svelte';
import { RAIL_DIVIDER } from './nav';
import { noServerAt } from '../../../test-setup';

noServerAt('/api/downloads/seen');

const mocks = vi.hoisted(() => ({
	session: { isAdmin: true, isSignedIn: true },
	saved: { items: [] as { id: string; name: string; query: string }[], ensure: () => {} },
	fetchOnto: vi.fn(async () => {}),
	handleDrop: vi.fn(async () => {})
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: mocks.session }));
vi.mock('$lib/search/saved-searches.svelte', () => ({ savedSearches: mocks.saved }));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: { url: new URL('http://localhost/browse') }
}));
vi.mock('$lib/library/aimed-drop.svelte', async (original) => ({
	...(await original<typeof import('$lib/library/aimed-drop.svelte')>()),
	fetchOnto: mocks.fetchOnto
}));
vi.mock('$lib/capture/capture.svelte', async (original) => {
	const real = await original<typeof import('$lib/capture/capture.svelte')>();
	real.capture.handleDrop = mocks.handleDrop;
	return real;
});

let host: HTMLElement;
let instance: ReturnType<typeof mount> | null = null;

afterEach(() => {
	if (instance) unmount(instance);
	instance = null;
	host?.remove();
	vi.useRealTimers();
	mocks.fetchOnto.mockClear();
	mocks.handleDrop.mockClear();
	mocks.session.isAdmin = true;
	rail.reset();
	rail.editing = false;
});

function render() {
	if (instance) unmount(instance);
	host = document.createElement('div');
	document.body.append(host);
	instance = mount(Rail, { target: host });
	flushSync();
}

const row = (id: string) => host.querySelector(`a[data-rail-row="${id}"]`) as HTMLElement;
const rowBox = (id: string) => row(id).closest('.row') as HTMLElement;
const button = (name: string) =>
	[...host.querySelectorAll('button')].find((each) => each.textContent?.trim() === name) as
		HTMLButtonElement | undefined;
const after = (id: string) => rail.order[rail.order.indexOf(id) + 1];

/** A carried thing, as the browser hands it to a handler. */
function transfer(initial: Record<string, string> = {}) {
	const store = new Map(Object.entries(initial));
	return {
		effectAllowed: 'none',
		dropEffect: 'none',
		get types() {
			return Array.from(store.keys());
		},
		setData: (type: string, value: string) => void store.set(type, value),
		getData: (type: string) => store.get(type) ?? ''
	};
}

function drag(
	type: string,
	target: Element,
	data: ReturnType<typeof transfer> | null,
	clientY = 0,
	relatedTarget: Element | null = null
): Event {
	const event = new Event(type, { bubbles: true, cancelable: true });
	Object.defineProperty(event, 'dataTransfer', { value: data });
	Object.defineProperty(event, 'clientY', { value: clientY });
	Object.defineProperty(event, 'relatedTarget', { value: relatedTarget });
	target.dispatchEvent(event);
	flushSync();
	return event;
}

function key(target: HTMLElement, name: string): KeyboardEvent {
	const event = new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true });
	target.dispatchEvent(event);
	flushSync();
	return event;
}

function click(target: HTMLElement): MouseEvent {
	const event = new MouseEvent('click', { bubbles: true, cancelable: true });
	target.dispatchEvent(event);
	flushSync();
	return event;
}

describe('arranging from the keyboard', () => {
	it('moves the focused row down one place with the down arrow, and keeps the focus on it', async () => {
		render();
		rail.editing = true;
		flushSync();

		const pressed = key(row('people'), 'ArrowDown');

		expect(pressed.defaultPrevented).toBe(true);
		expect(after('sites')).toBe('people');
		await vi.waitFor(() => expect(document.activeElement).toBe(row('people')));
	});

	it('moves it up with the up arrow', async () => {
		render();
		rail.editing = true;
		flushSync();

		key(row('sites'), 'ArrowUp');

		await vi.waitFor(() => expect(after('sites')).toBe('people'));
	});

	it('leaves the mode on Escape', () => {
		render();
		rail.editing = true;
		flushSync();

		key(row('people'), 'Escape');

		expect(rail.editing).toBe(false);
		expect(button('Done')).toBeUndefined();
	});

	it('does nothing with an arrow outside the mode, so the page can scroll', () => {
		render();
		const before = [...rail.order];

		const pressed = key(row('people'), 'ArrowDown');

		expect(pressed.defaultPrevented).toBe(false);
		expect(rail.order).toEqual(before);
	});
});

describe('the two ways out of the mode', () => {
	it('Cancel puts the rail back as it was when arranging began', async () => {
		render();
		const before = [...rail.order];
		rail.hold();
		rail.editing = true;
		flushSync();
		key(row('people'), 'ArrowDown');
		await vi.waitFor(() => expect(rail.order).not.toEqual(before));

		button('Cancel')?.click();
		flushSync();

		expect(rail.order).toEqual(before);
		expect(rail.editing).toBe(false);
	});

	it('Done keeps what was moved', async () => {
		render();
		const before = [...rail.order];
		rail.hold();
		rail.editing = true;
		flushSync();
		key(row('people'), 'ArrowDown');
		await vi.waitFor(() => expect(rail.order).not.toEqual(before));

		button('Done')?.click();
		flushSync();

		expect(after('sites')).toBe('people');
		expect(rail.editing).toBe(false);
	});

	it('a row put away with its close press leaves the rail', async () => {
		render();
		rail.editing = true;
		flushSync();

		(host.querySelector('button[aria-label="Hide Tags"]') as HTMLButtonElement).click();

		await vi.waitFor(() => expect(row('tags')).toBeNull());
		expect(rail.shows('tags')).toBe(false);
	});
});

describe('a click on a row while arranging', () => {
	it('does not follow the link', () => {
		render();
		rail.editing = true;
		flushSync();

		expect(click(row('people')).defaultPrevented).toBe(true);
	});

	it('follows it outside the mode', () => {
		render();

		expect(click(row('people')).defaultPrevented).toBe(false);
	});
});

describe('holding the mouse on a row', () => {
	function pointer(type: string, target: HTMLElement, pointerType: string) {
		const event = new MouseEvent(type, { bubbles: true, cancelable: true });
		Object.defineProperty(event, 'pointerType', { value: pointerType });
		target.dispatchEvent(event);
		flushSync();
	}

	it('turns the mode on, and the click that ends the hold goes nowhere', () => {
		vi.useFakeTimers();
		render();

		pointer('pointerdown', row('tags'), 'mouse');
		vi.advanceTimersByTime(500);
		flushSync();

		expect(rail.editing).toBe(true);
		expect(click(row('tags')).defaultPrevented).toBe(true);
	});

	it('is only a click when let go early', () => {
		vi.useFakeTimers();
		render();

		pointer('pointerdown', row('tags'), 'mouse');
		vi.advanceTimersByTime(200);
		pointer('pointerup', row('tags'), 'mouse');
		vi.advanceTimersByTime(500);
		flushSync();

		expect(rail.editing).toBe(false);
	});

	it('is left to the menu for a finger', () => {
		vi.useFakeTimers();
		render();

		pointer('pointerdown', row('tags'), 'touch');
		vi.advanceTimersByTime(1000);
		flushSync();

		expect(rail.editing).toBe(false);
	});
});

describe('dragging a row while arranging', () => {
	/* jsdom lays nothing out, so every box is at 0: a pointer below 0 is past a row's middle. */
	it('lands it after the row it is held below', () => {
		render();
		rail.editing = true;
		flushSync();
		const data = transfer();

		drag('dragstart', row('tags'), data);
		const over = drag('dragover', rowBox('people'), data, 40);
		drag('drop', rowBox('people'), data, 40);

		expect(over.defaultPrevented).toBe(true);
		expect(data.dropEffect).toBe('move');
		expect(after('people')).toBe('tags');
	});

	it('lands it before the row it is held above', () => {
		render();
		rail.editing = true;
		flushSync();
		const data = transfer();

		drag('dragstart', row('tags'), data);
		drag('dragover', rowBox('sites'), data, -40);

		expect(after('tags')).toBe('sites');
	});

	it('cannot be picked up outside the mode', () => {
		render();
		const before = [...rail.order];
		const data = transfer();

		drag('dragstart', row('tags'), data);
		const over = drag('dragover', rowBox('people'), data, 40);

		expect(over.defaultPrevented).toBe(false);
		expect(rail.order).toEqual(before);
	});

	it('lands at the end of the bottom half when let go below the band', () => {
		render();
		rail.editing = true;
		flushSync();
		const nav = host.querySelector('nav') as HTMLElement;
		const data = transfer();

		drag('dragstart', row('tags'), data);
		drag('dragover', nav, data, 40);
		expect(host.querySelector('.group.footer')?.classList.contains('over')).toBe(true);
		drag('drop', nav, data, 40);

		expect(rail.order.at(-1)).toBe('tags');
	});

	it('lands first below the rule when let go on the band between the halves', () => {
		render();
		rail.editing = true;
		flushSync();
		const nav = host.querySelector('nav') as HTMLElement;
		const data = transfer();

		drag('dragstart', row('tags'), data);
		drag('dragover', nav, data, 0);
		drag('drop', nav, data, 0);

		expect(after(RAIL_DIVIDER)).toBe('tags');
	});

	it('lights nothing once the pointer leaves the rail', () => {
		render();
		rail.editing = true;
		flushSync();
		const nav = host.querySelector('nav') as HTMLElement;
		const data = transfer();
		drag('dragstart', row('tags'), data);
		drag('dragover', nav, data, -40);
		expect(host.querySelector('.group.over')).not.toBeNull();

		drag('dragleave', rowBox('people'), data, 0, rowBox('sites'));
		expect(host.querySelector('.group.over')).not.toBeNull();

		drag('dragleave', rowBox('sites'), data, 0, document.body);

		expect(host.querySelector('.group.over')).toBeNull();
	});

	/* An element coming under the pointer gets `dragenter` alone, and a drop then is decided on it. */
	it('lands in the lit half when let go as another element comes under the pointer', () => {
		render();
		rail.editing = true;
		flushSync();
		const nav = host.querySelector('nav') as HTMLElement;
		const data = transfer();

		drag('dragstart', row('tags'), data);
		drag('dragover', nav, data, 40);
		const entered = drag('dragenter', button('Cancel')!, data, 40);
		expect(host.querySelector('.group.footer')?.classList.contains('over')).toBe(true);
		drag('drop', button('Cancel')!, data, 40);

		expect(entered.defaultPrevented).toBe(true);
		expect(rail.order.at(-1)).toBe('tags');
	});

	it('stays where the rows showed it when let go as a gap between them slides past', () => {
		render();
		rail.editing = true;
		flushSync();
		const data = transfer();

		drag('dragstart', row('tags'), data);
		drag('dragover', rowBox('people'), data, 40);
		const gap = rowBox('people').parentElement!;
		const entered = drag('dragenter', gap, data, -40);
		drag('drop', gap, data, -40);

		expect(entered.defaultPrevented).toBe(true);
		expect(after('people')).toBe('tags');
	});

	it('moves nothing when let go after the drag was ended', () => {
		render();
		rail.editing = true;
		flushSync();
		const nav = host.querySelector('nav') as HTMLElement;
		const data = transfer();
		drag('dragstart', row('tags'), data);
		drag('dragover', nav, data, 40);
		drag('dragend', row('tags'), data);
		const before = [...rail.order];

		drag('drop', nav, data, 40);

		expect(rail.order).toEqual(before);
	});
});

describe('a link from another tab dropped on a destination row', () => {
	const link = () => transfer({ 'text/uri-list': 'https://example.test/clip' });

	it('on Favorites, fetches it as a favorite', () => {
		render();

		const over = drag('dragover', rowBox('favorites'), link());
		expect(over.defaultPrevented).toBe(true);
		expect(rowBox('favorites').classList.contains('taking')).toBe(true);
		drag('drop', rowBox('favorites'), link());

		expect(mocks.fetchOnto).toHaveBeenCalledWith(
			'https://example.test/clip',
			'favorite',
			null,
			'Favorites'
		);
		expect(rowBox('favorites').classList.contains('taking')).toBe(false);
	});

	it('on Downloads, is the window plain fetch', () => {
		render();

		drag('dragenter', rowBox('downloads'), link());
		drag('drop', rowBox('downloads'), link());

		expect(mocks.handleDrop).toHaveBeenCalledTimes(1);
		expect(mocks.fetchOnto).not.toHaveBeenCalled();
	});

	it('stops looking taken when the pointer leaves the row, not when it crosses its label', () => {
		render();
		drag('dragenter', rowBox('favorites'), link());

		drag('dragleave', rowBox('favorites'), link(), 0, row('favorites'));
		expect(rowBox('favorites').classList.contains('taking')).toBe(true);

		drag('dragleave', rowBox('favorites'), link(), 0, null);
		expect(rowBox('favorites').classList.contains('taking')).toBe(false);
	});

	it('is not taken by a row that is not a destination', () => {
		render();

		const over = drag('dragover', rowBox('tags'), link());
		drag('drop', rowBox('tags'), link());

		expect(over.defaultPrevented).toBe(false);
		expect(mocks.fetchOnto).not.toHaveBeenCalled();
		expect(mocks.handleDrop).not.toHaveBeenCalled();
	});
});
