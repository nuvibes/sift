/* An entity page's tabs: one sideways line on a phone, the empty ones last and the lit one in view. */
import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import EntityTabs, { emptyLast } from './EntityTabs.svelte';

const tab = (id: string, count?: number, attention?: string) => ({
	id,
	label: id,
	href: `/people/1?show=${id}`,
	count,
	attention
});
const TABS = [tab('files', 53), tab('loops', 0), tab('tags', 9), tab('music', 0), tab('history')];

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	phoneWidth.yes = false;
	host?.remove();
	vi.restoreAllMocks();
});

function draw(current = 'files') {
	host = document.createElement('div');
	document.body.append(host);
	const props = reactiveProps({ tabs: TABS, current, label: 'What to show' });
	drawn = mount(EntityTabs, { target: host, props }) as Record<string, unknown>;
	flushSync();
	return props;
}

const drawnIds = () =>
	[...host.querySelectorAll('a.tab')].map((one) => one.getAttribute('href')?.split('=')[1]);

describe('the order on a phone', () => {
	it('puts the empty tabs after the rest, each part in its own order', () => {
		expect(emptyLast(TABS).map((one) => one.id)).toEqual([
			'files',
			'tags',
			'history',
			'loops',
			'music'
		]);
	});

	it('leaves an empty tab something waits on where it is', () => {
		const waiting = [tab('history', 0, 'One waits on you'), tab('files', 3)];
		expect(emptyLast(waiting).map((one) => one.id)).toEqual(['history', 'files']);
	});
});

describe('the strip', () => {
	it('is the plain row on a wide window, in the order given', () => {
		draw();
		expect(host.querySelector('.strip')).toBeNull();
		expect(drawnIds()).toEqual(TABS.map((one) => one.id));
	});

	it('is one scrolling line on a phone', () => {
		phoneWidth.yes = true;
		draw();
		expect(host.querySelector('.strip [data-scroll-area-viewport]')).not.toBeNull();
		expect(drawnIds()).toEqual(emptyLast(TABS).map((one) => one.id));
	});

	it('brings the lit tab to the middle when it is out of view, and leaves one in view', () => {
		phoneWidth.yes = true;
		vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (
			this: Element
		) {
			if (this.hasAttribute('data-scroll-area-viewport')) return new DOMRect(0, 0, 300, 40);
			if (this.getAttribute('href')?.endsWith('history')) return new DOMRect(400, 0, 100, 28);
			return new DOMRect(10, 0, 60, 28);
		});
		const props = draw();
		const strip = host.querySelector('[data-scroll-area-viewport]') as HTMLElement;
		expect(strip.scrollLeft).toBe(0);
		props.current = 'history';
		flushSync();
		expect(strip.scrollLeft).toBe(300);
	});
});
