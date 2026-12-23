// SPDX-License-Identifier: AGPL-3.0-or-later
/* Whether a page still stands on what an act was asked about, read after the act: from a page that
 * was taken down, one that moved to another thing in place, and one being left. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	navigating: { to: null as null | { url: URL } },
	page: { params: { id: 'one' }, url: new URL('http://localhost/people/one') }
}));
vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	mocks.page = reactiveProps(mocks.page);
	return { page: mocks.page, navigating: mocks.navigating };
});
await import('$app/state');
const { stillHere } = await import('./still-here');

let here: ReturnType<typeof stillHere>;
let anywhere: ReturnType<typeof stillHere>;
let derivedId: () => string;
let drawn: ReturnType<typeof mount> | undefined;

/* A page as every one is set up: its id a `$derived` of the address. */
function Page() {
	const id = $derived(mocks.page.params.id);
	derivedId = () => id;
	here = stillHere(() => id);
	anywhere = stillHere();
}

const going = (href: string) => (mocks.navigating.to = { url: new URL(href, 'http://localhost') });

beforeEach(() => {
	mocks.navigating.to = null;
	mocks.page.params = { id: 'one' };
	mocks.page.url = new URL('http://localhost/people/one');
	drawn = mount(Page as never, { target: document.body });
	flushSync();
	expect(derivedId()).toBe('one');
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
});

it('is yes on the page the act was asked on', () => {
	expect(here('one')).toBe(true);
	expect(anywhere()).toBe(true);
});

it('is no once the page is about another thing in place, and yes again back on the first', () => {
	mocks.page.params = { id: 'two' };
	expect(here('one')).toBe(false);
	expect(here('two')).toBe(true);
	mocks.page.params = { id: 'one' };
	expect(here('one')).toBe(true);
});

it('is no once the page is taken down, whatever its id then reads as', () => {
	unmount(drawn!);
	drawn = undefined;
	mocks.page.params = { id: 'two' };
	flushSync();
	// What makes a comparison with the page's own id useless here.
	expect(derivedId()).toBe('one');
	expect(here('one')).toBe(false);
	expect(here.about('one')).toBe(false);
	expect(anywhere()).toBe(false);
});

it('is no while a press to another screen is on its way, and yes through a change of tab', () => {
	going('/people/one?show=sites');
	expect(here('one')).toBe(true);
	going('/browse');
	expect(here('one')).toBe(false);
	// The press may come to nothing: what the page holds is still about it.
	expect(here.about('one')).toBe(true);
	expect(here.about('two')).toBe(false);
	expect(anywhere()).toBe(false);
});
