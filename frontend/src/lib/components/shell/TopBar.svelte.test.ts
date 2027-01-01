import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import { applyStyles, removeStyles } from '$lib/design/testing-styles';
import TopBar from './TopBar.svelte';
import topBarSource from './TopBar.svelte?raw';
import searchBoxSource from './SearchBox.svelte?raw';
import screenMenusSource from './ScreenMenus.svelte?raw';
import { vault } from '$lib/shell/vault.svelte';
import { noServerAt } from '../../../test-setup';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { PHONE_SHEET, screenBar } from './screen-bar.svelte';
import { searchBox } from '$lib/search/search.svelte';
import { gridAutoplay } from '$lib/grid/autoplay.svelte';
import { pageTrail } from './trail.svelte';

noServerAt('/api/semantic/available', '/api/messages/unread');

const mocks = vi.hoisted(() => ({
	session: {
		isAdmin: true,
		isSignedIn: true,
		viewer: { id: 'u1', username: 'kate', role: 'admin' }
	}
}));
vi.mock('$lib/shell/session.svelte', () => ({ session: mocks.session }));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: { url: new URL('http://localhost/browse'), state: {}, route: { id: '/browse' } }
}));
vi.mock('$app/navigation', () => ({ goto: () => Promise.resolve(), afterNavigate: vi.fn() }));

let host: HTMLElement;

beforeEach(() => {
	vault.loaded = true;
});

afterEach(() => {
	mocks.session.isAdmin = true;
	mocks.session.isSignedIn = true;
	vault.loaded = false;
	vault.unlocked = false;
	host?.remove();
});

function named(root: HTMLElement): string[] {
	return [...root.querySelectorAll('button')].map((button) =>
		[
			button.getAttribute('aria-label') ?? '',
			...[...button.querySelectorAll('[aria-label]')].map(
				(inner) => inner.getAttribute('aria-label') ?? ''
			),
			button.textContent?.trim() ?? ''
		].join(' ')
	);
}

function render() {
	host = document.createElement('div');
	document.body.append(host);
	mount(TopBar, { target: host });
	flushSync();
	return host;
}

describe('the account control', () => {
	it('is not on the bar at all', () => {
		render();

		expect(host.querySelector('.session')).toBeNull();
		expect(named(host).join(' ').toLowerCase()).not.toContain('signed in as');
	});
});

describe('what else is on it', () => {
	it('carries the sidebar toggle, the hidden-items control and Add', () => {
		render();

		const joined = named(host).join(' | ').toLowerCase();

		expect(joined).toContain('sidebar');
		expect(joined).not.toContain('saved filters');
		expect(joined).toContain('lock hidden');
		expect(joined).toContain('add');

		expect(joined).toContain('filter');
		expect(joined).toContain('sort by');
		expect(joined).toContain('preview');
	});

	it('draws them unavailable, rather than merely drawing them', () => {
		render();

		const nameOf = (one: Element) => (one.getAttribute('aria-label') || words(one)).toLowerCase();

		const off = [...host.querySelectorAll('button')].filter((one) => one.disabled);
		const names = off.map(nameOf);

		expect(names).toContain('filter');
		expect(names).toContain('sort by');

		const saved = [...host.querySelectorAll('button')].find((one) =>
			nameOf(one).includes('saved filters')
		);
		expect(saved).toBeUndefined();

		const slider = host.querySelector('input[type="range"]');
		expect(slider).not.toBeNull();
		expect((slider as HTMLInputElement).disabled).toBe(true);
	});

	it('leaves the hidden-items control off until the vault has said which way it is', () => {
		vault.loaded = false;
		render();

		const joined = named(host).join(' | ').toLowerCase();
		expect(joined).not.toContain('lock hidden');
		expect(joined).toContain('sidebar');
		expect(joined).toContain('add');
	});

	it('and offers the hidden-items control to a guest as well', () => {
		mocks.session.isAdmin = false;
		render();

		expect(named(host).join(' ').toLowerCase()).toContain('lock hidden');
	});
});

describe('the bar short of room', () => {
	afterEach(() => {
		removeStyles();
		screenBar.compact = false;
	});

	it('draws a shorter track and a closer Add, and keeps them on the bar', () => {
		screenBar.compact = true;
		render();
		const bar = host.querySelector('.topbar') as HTMLElement;
		expect(bar.classList.contains('compact')).toBe(true);
		applyStyles(topBarSource, bar);
		const track = getComputedStyle(bar.querySelector('.size .steps') as HTMLElement);
		expect(track.inlineSize.replace(/\s+/g, ' ')).toBe('calc(var(--control-height) * 4 / 3)');
		expect(
			getComputedStyle(bar.querySelector('.trailing') as HTMLElement).getPropertyValue('gap')
		).toBe('var(--space-2)');
		expect(bar.querySelector('.trailing .size')).not.toBeNull();
	});
});

describe('the tile size, at every width', () => {
	it('stays on the bar, and nothing hands it to the row below', () => {
		render();
		expect(host.querySelector('.trailing .size')).not.toBeNull();
		expect(topBarSource).not.toMatch(/class:gone|sizeHome/);
		expect(screenBar.tools.panels ?? []).toEqual([]);
	});
});

describe('the labels on the bar', () => {
	function tooltipTags(text: string): string[] {
		const tags: string[] = [];
		for (let at = text.indexOf('<Tooltip'); at !== -1; at = text.indexOf('<Tooltip', at + 1)) {
			let depth = 0;
			let end = at;
			for (; end < text.length; end += 1) {
				const char = text[end];
				if (char === '{') depth += 1;
				else if (char === '}') depth -= 1;
				else if (char === '>' && depth === 0) break;
			}
			tags.push(text.slice(at, end + 1));
		}
		return tags;
	}

	it.each([
		['TopBar', topBarSource, /placement="bottom"/],
		['ScreenMenus', screenMenusSource, /placement=\{labelSide\}/]
	])('%s opens every label away from the top of the window', (_name, text, side) => {
		const tags = tooltipTags(text);
		expect(tags.length, 'no labels found, so this proves nothing').toBeGreaterThan(0);
		for (const tag of tags) expect(tag, tag).toMatch(side);
	});
});

describe("the bar at a phone's width", () => {
	afterEach(() => {
		removeStyles();
		phoneWidth.yes = false;
		screenBar.close();
		const done = Symbol('done');
		screenBar.publish(done, {});
		screenBar.release(done);
	});

	it("packs the squares that decide the screen at the start and the window's at the end", () => {
		render();
		const bar = host.querySelector('.topbar') as HTMLElement;
		const media =
			'@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px)';
		expect(topBarSource, 'the bar has no phone rule').toContain(media);
		applyStyles(topBarSource.replaceAll(media, '@media screen'), bar);

		expect(getComputedStyle(bar).gridTemplateColumns).toBe('minmax(0, 1fr) max-content');
		expect(getComputedStyle(host.querySelector('.lead') as HTMLElement).justifyContent).toBe(
			'flex-start'
		);
		expect(getComputedStyle(host.querySelector('.actions') as HTMLElement).justifyContent).toBe(
			'flex-end'
		);
		expect(getComputedStyle(host.querySelector('.collapse') as HTMLElement).display).toBe('none');
		expect(getComputedStyle(host.querySelector('.preview') as HTMLElement).display).toBe('none');
	});

	it('draws a search square over cards, which opens the search the shortcut opens', () => {
		phoneWidth.yes = true;
		screenBar.publish(Symbol('people'), { filterable: true, subject: 'person' });
		render();

		expect(host.querySelector('.search'), 'the field is still on the bar').toBeNull();
		const search = host.querySelector('button[aria-label="Search"]') as HTMLButtonElement;
		expect(search, 'no search square').not.toBeNull();
		const before = searchBox.sheetWanted;
		search.click();
		flushSync();
		expect(searchBox.sheetWanted).toBe(before + 1);
	});

	it('draws Filter and Sort as one control that opens the sheet, and no pair', () => {
		phoneWidth.yes = true;
		screenBar.publish(Symbol('wall'), {
			filterable: true,
			sorts: [{ value: 'newest', label: 'Newest first' }]
		});
		render();

		expect(host.querySelector('button[aria-label="Filter"]'), 'the pair is still drawn').toBeNull();
		const both = host.querySelector('button[aria-label="Filter and sort"]') as HTMLButtonElement;
		expect(both.disabled).toBe(false);
		both.click();
		flushSync();
		expect(screenBar.open).toBe(PHONE_SHEET);
		expect(both.getAttribute('aria-expanded')).toBe('true');
	});

	it('opens the sheet on a screen that orders and does not filter', () => {
		phoneWidth.yes = true;
		screenBar.publish(Symbol('wall'), {
			filterable: 'Nothing to filter here',
			sorts: [{ value: 'newest', label: 'Newest first' }]
		});
		render();

		const both = host.querySelector('button[aria-label="Filter and sort"]') as HTMLButtonElement;
		expect(both.disabled).toBe(false);
	});

	const buttons = () =>
		[...host.querySelectorAll('button')]
			.filter((one) => !one.closest('.collapse, .preview'))
			.map((one) => one.getAttribute('aria-label') ?? '');

	it('holds nothing over a screen that neither filters nor orders, and gives its height back', () => {
		phoneWidth.yes = true;
		screenBar.publish(Symbol('organize'), { filterable: 'Nothing to filter here' });
		render();

		expect(buttons()).toEqual([]);
		const bar = host.querySelector('.topbar') as HTMLElement;
		expect(bar.classList.contains('bare')).toBe(true);
		const media =
			'@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px)';
		applyStyles(topBarSource.replaceAll(media, '@media screen'), bar);
		expect(getComputedStyle(bar).height).toBe('var(--safe-top)');
	});

	it('leaves Hidden and Messages to Library and More, over a wall and off one', () => {
		phoneWidth.yes = true;
		screenBar.publish(Symbol('wall'), { filterable: true });
		render();

		expect(buttons().join(' ')).not.toMatch(/Hidden|Messages/);
		expect(buttons()).toHaveLength(3);
		expect(host.querySelector('.reserved'), 'a place is held for nothing').toBeNull();
	});

	it('offers a guest no Add over a wall', () => {
		phoneWidth.yes = true;
		mocks.session.isAdmin = false;
		screenBar.publish(Symbol('wall'), { filterable: true });
		render();
		expect(buttons()).not.toContain('Add');
	});

	it('keeps its height when a tab of the same page has nothing to filter', () => {
		phoneWidth.yes = true;
		const wall = Symbol('wall');
		screenBar.publish(wall, { filterable: true });
		render();
		screenBar.release(wall);
		flushSync();

		expect(buttons()).toEqual([]);
		expect(host.querySelector('.topbar')?.classList.contains('bare')).toBe(false);
	});

	it('stands for what a screen puts up there itself', () => {
		phoneWidth.yes = true;
		const sound = createRawSnippet(() => ({ render: () => '<button aria-label="Mute"></button>' }));
		screenBar.publish(Symbol('own'), { topExtra: sound });
		render();
		expect(buttons()).toEqual(['Mute']);
		expect(host.querySelector('.topbar')?.classList.contains('bare')).toBe(false);
	});

	it('stands for a panel a screen opens from there', () => {
		phoneWidth.yes = true;
		const content = (() => undefined) as never;
		const keys = { id: 'keys', icon: 'settings' as const, label: 'Shortcuts', content };
		screenBar.publish(Symbol('own'), { panels: [{ ...keys, atTheTop: true }] });
		render();
		expect(buttons()).toEqual(['Shortcuts']);
		expect(host.querySelector('.topbar')?.classList.contains('bare')).toBe(false);
	});

	it('keeps the search field on one line with its mode pair, taking what the pair leaves', () => {
		render();
		const media =
			'@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px)';
		const box = host.querySelector('.search') as HTMLElement;
		applyStyles(searchBoxSource.replaceAll(media, '@media screen'), box);

		const fields = host.querySelector('.fields') as HTMLElement;
		expect(getComputedStyle(fields).flexWrap).toBe('nowrap');
		const field = host.querySelector('.text-input') as HTMLElement;
		expect(getComputedStyle(field).flexGrow).toBe('1');
		expect(getComputedStyle(field).minInlineSize).toBe('0px');
	});

	it('leaves every control in its row on a desktop window', () => {
		render();
		applyStyles(topBarSource, host.querySelector('.topbar'));
		expect(getComputedStyle(host.querySelector('.collapse') as HTMLElement).display).toBe(
			'contents'
		);
	});
});

describe('the centre group and the two ends', () => {
	afterEach(() => {
		removeStyles();
		screenBar.barEnd = 0;
	});

	it('draws the menus and the search box as one group between equal ends', () => {
		render();
		const bar = host.querySelector('.topbar') as HTMLElement;
		applyStyles(topBarSource, bar);

		const centre = bar.querySelector(':scope > .centre') as HTMLElement;
		expect(centre.querySelector('[role="group"][aria-label="What is on screen"]')).not.toBeNull();
		expect(centre.querySelector('form.search')).not.toBeNull();
		expect(
			bar.querySelector('.lead [role="group"]'),
			'the menus are still at the start'
		).toBeNull();
		expect(getComputedStyle(bar).gridTemplateColumns).toBe(
			'minmax(max-content, 1fr) auto minmax(max-content, 1fr)'
		);
	});

	it('caps the group by the end group, so each end has room for it', () => {
		screenBar.barEnd = 312;
		render();
		const bar = host.querySelector('.topbar') as HTMLElement;
		expect(bar.style.getPropertyValue('--bar-end')).toBe('312px');
		expect(bar.style.getPropertyValue('--centre-floor')).toBe('227px');
		applyStyles(topBarSource, bar);
		const cap = getComputedStyle(bar.querySelector('.centre') as HTMLElement).maxInlineSize;
		expect(cap.replace(/\s+/g, ' ')).toBe(
			'max(var(--centre-floor), 100cqi - 2 * (var(--bar-end) + var(--space-3)))'
		);
	});

	it('packs the ends against the group, the collapse and Add at the edges', () => {
		render();
		const bar = host.querySelector('.topbar') as HTMLElement;
		applyStyles(topBarSource, bar);

		const trail = getComputedStyle(host.querySelector('.trail') as HTMLElement);
		expect(trail.minInlineSize).toBe('0px');
		expect(trail.contain).toBe('inline-size');
		expect(getComputedStyle(host.querySelector('.actions') as HTMLElement).justifyContent).toBe(
			'flex-start'
		);
		const trailing = host.querySelector('.trailing') as HTMLElement;
		expect(getComputedStyle(trailing).marginInlineStart).toBe('auto');
		expect(getComputedStyle(trailing).flexShrink).toBe('0');
		expect(getComputedStyle(host.querySelector('.near') as HTMLElement).flexShrink).toBe('0');
		expect(getComputedStyle(bar).getPropertyValue('gap')).toBe('var(--space-3)');
	});
});

describe('the order of the controls about the whole window', () => {
	afterEach(() => {
		const done = Symbol('done');
		screenBar.publish(done, {});
		screenBar.release(done);
	});

	it('draws Hidden between the play control and what the screen puts up', () => {
		const sound = createRawSnippet(() => ({
			render: () => '<button aria-label="Mute everything"></button>'
		}));
		screenBar.publish(Symbol('theater'), {
			playable: true,
			playLabel: 'Play everything',
			topExtra: sound
		});
		render();

		const order = [...(host.querySelector('.actions') as HTMLElement).querySelectorAll('button')]
			.map((button) => button.getAttribute('aria-label') ?? '')
			.filter((label) => /Play everything|Unlock Hidden|Mute everything/.test(label));
		expect(order).toEqual(['Play everything', 'Unlock Hidden', 'Mute everything']);
	});
});

describe('the preview control on a wall of files', () => {
	afterEach(() => {
		if (gridAutoplay.mode === 'visible') gridAutoplay.toggle();
		const done = Symbol('done');
		screenBar.publish(done, {});
		screenBar.release(done);
	});

	it('offers everything visible from hover, and hover back once pressed', () => {
		screenBar.publish(Symbol('browse'), { playable: true });
		render();
		const names = () => named(host).filter((name) => /^Preview /.test(name));

		expect(names()[0]).toMatch(/^Preview everything visible/);

		gridAutoplay.toggle();
		flushSync();

		expect(names()[0], 'the lit control still named the state it was in').toMatch(
			/^Preview on hover/
		);
	});
});

describe("the screen's trail, on the search box's line", () => {
	const owner = Symbol('a frame');

	afterEach(() => {
		pageTrail.unsay(owner);
		phoneWidth.yes = false;
	});

	it('draws the trail the frame said, the current page last and not a link', () => {
		pageTrail.say(owner, [{ label: 'People', href: '/people' }, { label: 'Somebody' }]);
		const bar = render();

		const trail = bar.querySelector('.lead nav[aria-label="Breadcrumb"]');
		expect(trail, 'no trail in the bar').not.toBeNull();
		expect(trail!.querySelector('a')?.textContent?.trim()).toBe('People');
		expect(trail!.querySelector('[aria-current="page"]')?.textContent?.trim()).toBe('Somebody');
	});

	it('draws it to fit, ending in an ellipsis, never folded to a press', () => {
		pageTrail.say(owner, [{ label: 'People', href: '/people' }, { label: 'Somebody' }]);
		const bar = render();

		const trail = bar.querySelector('.lead nav[aria-label="Breadcrumb"]')!;
		expect(trail.classList.contains('fit')).toBe(true);
		expect(trail.querySelector('a')?.textContent?.trim()).toBe('People');
		expect(trail.querySelector('button.fold')).toBeNull();
	});

	it('keeps the room on a screen with no trail, so the bar keeps one shape', () => {
		const bar = render();
		expect(bar.querySelector('.lead .trail')).not.toBeNull();
		expect(bar.querySelector('nav[aria-label="Breadcrumb"]')).toBeNull();
	});

	it('draws no trail on a phone, where the page draws it', () => {
		phoneWidth.yes = true;
		pageTrail.say(owner, [{ label: 'People', href: '/people' }, { label: 'Somebody' }]);
		const bar = render();
		expect(bar.querySelector('nav[aria-label="Breadcrumb"]')).toBeNull();
	});
});
