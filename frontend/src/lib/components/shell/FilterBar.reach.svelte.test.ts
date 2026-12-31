import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import source from './FilterBar.svelte?raw';
import { panelPlace } from './kept-clear.svelte';

/* What stays in reach: a chip pressed from the keyboard keeps it (so the address here is a live
   one), and a screen's title row stays clear of the open panel. */

const held = vi.hoisted(() => ({ gone: [] as string[], url: null as URL | null }));

vi.mock('$app/state', async () => {
	const { SvelteURL } = await import('svelte/reactivity');
	const url = new SvelteURL('http://x/browse');
	held.url = url;
	return { page: { url } };
});
vi.mock('$app/navigation', () => ({
	goto: vi.fn((where: string) => {
		held.gone.push(where);
		return Promise.resolve();
	})
}));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async () => ({ items: [], text: '', clauses: [], terms: {}, problems: [] })),
		post: vi.fn(async () => ({}))
	},
	ApiError: class extends Error {}
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));

const FilterBar = (await import('./FilterBar.svelte')).default;
await import('$app/state');

/** The live address the mocked page carries. */
function address(): URL {
	if (!held.url) throw new Error('the page mock was not loaded');
	return held.url;
}
const { screenBar, FILTERS_PANEL } = await import('./screen-bar.svelte');
const { filterStrip } = await import('./filter-strip.svelte');
const { keepClear } = await import('./kept-clear.svelte');

let drawn: Record<string, unknown> | undefined;
const owner = Symbol('a screen');

// Pinned, so a chip is there to be reached whatever the panel was left as.
beforeEach(() => localStorage.setItem('sift.filters.bar.pinned', 'yes'));

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	document.body.replaceChildren();
	screenBar.close();
	phoneWidth.yes = phoneWidth.sideways = false;
	vi.unstubAllGlobals();
	held.gone.length = 0;
});

it.each([
	['a presence chip, Has for No', '?tags=any&media=video', 'tags: No Tags'],
	["a tag's own chip, refused", '?tags=runway&media=video', 'tags: not runway']
])('keeps the keyboard on %s', async (_name, at, then) => {
	address().href = `http://x/browse${at}`;
	screenBar.publish(owner, { filterable: true });
	const host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
	flushSync();

	const chip = host.querySelector<HTMLElement>('.filters .chip .body');
	chip?.focus();
	chip?.click();
	address().href = `http://x${held.gone[0]}`;
	flushSync();

	expect(host.querySelector('.filters .chip .body')).toBe(chip);
	expect(document.activeElement).toBe(chip);
	expect(
		(chip?.closest('.chip')?.textContent ?? '')
			.replace(/[^\x20-\x7E]/g, '')
			.replace(/\s+/g, ' ')
			.trim()
	).toBe(then);
});

it('hangs the open panel below the title row a screen keeps clear', () => {
	vi.stubGlobal(
		'ResizeObserver',
		class {
			observe() {}
			unobserve() {}
			disconnect() {}
		}
	);
	address().href = 'http://x/tags/t1';
	screenBar.publish(owner, { filterable: true });
	const title = document.createElement('div');
	title.getBoundingClientRect = () => ({ bottom: 150 }) as DOMRect;
	const forget = keepClear(title);
	const host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
	screenBar.show(FILTERS_PANEL);
	flushSync();

	const row = host.querySelector<HTMLElement>('.bar-row');
	expect(row?.style.getPropertyValue('--panel-clear')).toBe('150px');
	forget();
});

it("hangs the panel from the bar's row, and never the phone's sheet", () => {
	phoneWidth.yes = true;
	address().href = 'http://x/browse';
	screenBar.publish(owner, { filterable: true });
	const host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
	flushSync();

	const hung = source.match(/\.bar-row > :global\((.+)\) \{/)?.[1];
	expect(hung, 'no rule hangs the panel').toBeTruthy();
	expect(host.querySelector('.bar-row > [data-side="bottom"]'), 'no sheet drawn').not.toBeNull();
	const hanging = [...host.querySelectorAll(`.bar-row > ${hung}`)];
	expect(hanging).toHaveLength(1);
	expect(hanging[0]?.querySelector('.panel-slot')).not.toBeNull();
});

it('gives the panel the height from the bar to the foot of the screen, and scrolls the rest', () => {
	const screen = document.createElement('div');
	screen.className = 'screen-box';
	screen.getBoundingClientRect = () => ({ bottom: 460 }) as DOMRect;
	const bar = document.createElement('div');
	bar.getBoundingClientRect = () => ({ bottom: 122 }) as DOMRect;
	screen.append(bar);
	const title = document.createElement('div');
	title.getBoundingClientRect = () => ({ bottom: 162 }) as DOMRect;
	expect(panelPlace(bar, null)).toEqual({ clear: 0, room: 338 });
	expect(panelPlace(bar, title)).toEqual({ clear: 40, room: 298 });
	expect(source).toMatch(/max-block-size: var\(--panel-room, none\);/);
});

it('keeps many chips to a third of the window, so the wall keeps its room', () => {
	address().href = 'http://x/browse?tags=beach';
	screenBar.publish(owner, { filterable: true });
	const host = document.createElement('div');
	document.body.append(host);
	drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
	flushSync();
	expect(host.querySelector('.filters > .scroll-root .narrowed .chip')).not.toBeNull();
	expect(source).toMatch(/\.filters > :global\(\.scroll-root\) \{\s*max-block-size: 33vh;/);
});

it('says in the panel what the wall behind it says when nothing matches', () => {
	const says = (href: string, tools: Parameters<typeof screenBar.publish>[1]) => {
		address().href = href;
		screenBar.publish(owner, tools);
		const host = document.createElement('div');
		document.body.append(host);
		drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
		screenBar.show(FILTERS_PANEL);
		flushSync();
		const said = host.querySelector('.says [role="status"] .note')?.textContent ?? '';
		unmount(drawn);
		drawn = undefined;
		host.remove();
		return said.replace(/[^\x20-\x7E]/g, '').trim();
	};
	const none = 'match these filters.';
	expect(says('http://x/browse?tags=beach', { filterable: true, count: 0 })).toContain(
		`No files ${none}`
	);
	expect(
		says('http://x/people?gender=female', { filterable: true, subject: 'person', count: 0 })
	).toContain(`No People ${none}`);
	expect(says('http://x/browse?tags=beach', { filterable: true, count: 2 })).toBe('');
	expect(says('http://x/browse', { filterable: true, count: 0 })).toBe('');
});

it('hands its row to the screen on a phone on its side, and draws it where no screen takes it', () => {
	address().href = 'http://x/browse?media=video';
	screenBar.publish(owner, { filterable: true });
	phoneWidth.yes = phoneWidth.sideways = true;
	const host = document.body.appendChild(document.createElement('div'));
	drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
	flushSync();
	expect(filterStrip.row).not.toBeNull();
	expect(host.querySelectorAll('.bar-row > .bar-fold')).toHaveLength(1);

	const giveBack = filterStrip.take(owner);
	flushSync();
	expect(host.querySelector('.bar-fold')).toBeNull();

	giveBack();
	flushSync();
	expect(host.querySelectorAll('.bar-row > .bar-fold')).toHaveLength(1);
});

it('hands over nothing where nothing filters the screen', () => {
	localStorage.clear();
	address().href = 'http://x/browse';
	screenBar.publish(owner, { filterable: true });
	phoneWidth.yes = phoneWidth.sideways = true;
	const host = document.body.appendChild(document.createElement('div'));
	drawn = mount(FilterBar, { target: host }) as Record<string, unknown>;
	flushSync();

	expect(filterStrip.row).toBeNull();
});
