/* The settings panel's two columns: choosing a section, walking what a search found with the
 * arrows, and opening a result over the screen somebody was on. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { createRawSnippet, flushSync, mount, tick, unmount } from 'svelte';
import SettingsShell from './SettingsShell.svelte';

const mocks = vi.hoisted(() => ({
	openSettings: vi.fn(),
	showSettingsSection: vi.fn(),
	revealNamed: vi.fn()
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true, isSignedIn: true } }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), afterNavigate: vi.fn() }));
vi.mock('$app/state', () => ({
	navigating: { to: null },
	page: { url: new URL('http://localhost/settings/general'), state: {} }
}));
vi.mock('$lib/settings-ui/settings-view', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings-view')>()),
	openSettings: mocks.openSettings,
	showSettingsSection: mocks.showSettingsSection
}));
vi.mock('$lib/settings-ui/settings-anchor.svelte', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings-anchor.svelte')>()),
	revealNamed: mocks.revealNamed
}));
/* Three settings found by one word: two by their name, one by its help alone. */
vi.mock('$lib/settings-ui/settings', async (original) => ({
	...(await original<typeof import('$lib/settings-ui/settings')>()),
	fetchSettings: async () => [
		{
			name: 'Playback',
			settings: [
				{ key: 'playback.beam', label: 'Lighthouse beam' },
				{ key: 'playback.tower', label: 'Tower', help: 'Dims every lighthouse picture.' }
			]
		},
		{ name: 'Privacy', settings: [{ key: 'privacy.lamp', label: 'Lighthouse lamp' }] }
	]
}));

/** Every row the search draws, in order. */
const WALK = [
	'found-playback',
	'found-playback-playback.beam',
	'found-playback-playback.tower',
	'found-privacy',
	'found-privacy-privacy.lamp'
];

const onselect = vi.fn<(id: string) => void>();
let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

const box = () => host.querySelector<HTMLInputElement>('.search-slot input')!;
const at = () => box().getAttribute('aria-activedescendant');

async function draw(inThePanel = true) {
	drawn = mount(SettingsShell, {
		target: host,
		props: {
			current: 'general',
			showingSection: true,
			onselect: inThePanel ? onselect : undefined,
			children: createRawSnippet(() => ({ render: () => '<p>A section.</p>' }))
		}
	});
	for (let round = 0; round < 6; round += 1) await tick();
	flushSync();
}

function type(words: string) {
	box().value = words;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	flushSync();
}

function key(name: string) {
	const event = new KeyboardEvent('keydown', { key: name, bubbles: true, cancelable: true });
	box().dispatchEvent(event);
	flushSync();
	return event;
}

function press(id: string) {
	const row = document.getElementById(id);
	if (!row) throw new Error(`no result ${id}`);
	row.click();
	flushSync();
}

beforeEach(() => {
	Element.prototype.scrollIntoView = vi.fn();
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

it('hands the section pressed in the list to the panel', async () => {
	await draw();
	const rows = [...host.querySelectorAll<HTMLElement>('.sections .item')];

	rows.find((one) => one.textContent?.includes('Playback'))?.click();

	expect(onselect).toHaveBeenCalledExactlyOnceWith('playback');
	expect(rows.find((one) => one.getAttribute('aria-current') === 'page')?.textContent).toContain(
		'General'
	);
});

describe('the arrows', () => {
	it('walk down every result across the sections, and round to the first', async () => {
		await draw();
		type('lighthouse');
		expect(at()).toBeNull();

		const walked = [...WALK, 'again'].map(() => {
			expect(key('ArrowDown').defaultPrevented).toBe(true);
			return at();
		});

		expect(walked).toEqual([...WALK, WALK[0]]);
		expect(document.getElementById(WALK[0])?.classList.contains('on')).toBe(true);
	});

	it('start from the last result going up', async () => {
		await draw();
		type('lighthouse');

		key('ArrowUp');
		expect(at()).toBe(WALK[4]);
		key('ArrowUp');
		expect(at()).toBe(WALK[3]);
	});

	it('start over when what is typed changes', async () => {
		await draw();
		type('lighthouse');
		key('ArrowDown');

		type('lighthouse b');

		expect(at()).toBeNull();
	});

	it('are left to the box while nothing is searched for', async () => {
		await draw();

		expect(key('ArrowDown').defaultPrevented).toBe(false);
		expect(at()).toBeNull();
	});

	it('choose what Enter opens, and the box empties', async () => {
		await draw();
		type('lighthouse');
		key('ArrowUp');

		key('Enter');

		expect(mocks.showSettingsSection).toHaveBeenCalledExactlyOnceWith(
			'privacy',
			'privacy.lamp',
			undefined
		);
		expect(box().value).toBe('');
		expect(host.querySelector('.sections')).not.toBeNull();
	});
});

describe('a result in the panel', () => {
	it('shows its section beside the search as it is typed', async () => {
		await draw();

		type('lighthouse');

		expect(onselect).toHaveBeenCalledExactlyOnceWith('playback');
	});

	it('that is a section opens the section', async () => {
		await draw();
		type('lighthouse');
		onselect.mockClear();

		press('found-privacy');

		expect(onselect).toHaveBeenCalledExactlyOnceWith('privacy');
		expect(mocks.showSettingsSection).not.toHaveBeenCalled();
		expect(mocks.revealNamed).not.toHaveBeenCalled();
	});

	it('that is a setting opens its section at its row', async () => {
		await draw();
		type('lighthouse');
		onselect.mockClear();

		press('found-playback-playback.tower');

		expect(mocks.showSettingsSection).toHaveBeenCalledExactlyOnceWith(
			'playback',
			'playback.tower',
			undefined
		);
		expect(onselect).not.toHaveBeenCalled();
	});

	it('that has a name and no address of its own is looked for by its name', async () => {
		await draw();
		type('network sharing');
		onselect.mockClear();

		press('found-privacy-Network sharing');

		expect(onselect).toHaveBeenCalledExactlyOnceWith('privacy');
		expect(mocks.revealNamed).toHaveBeenCalledExactlyOnceWith('Network sharing', 'privacy');
	});

	it('shows the sentence that matched only where its name did not', async () => {
		await draw();
		type('lighthouse');

		expect(document.getElementById(WALK[2])?.querySelector('.why')?.textContent?.trim()).toBe(
			'Dims every lighthouse picture.'
		);
		expect(document.getElementById(WALK[1])?.querySelector('.why')).toBeNull();
	});
});

it('opens a result over the screen it was searched from when it is not in the panel', async () => {
	await draw(false);
	type('network sharing');
	mocks.openSettings.mockClear();

	press('found-privacy-Network sharing');

	expect(mocks.openSettings).toHaveBeenCalledExactlyOnceWith('privacy', undefined, undefined);
	expect(mocks.revealNamed).toHaveBeenCalledExactlyOnceWith('Network sharing', 'privacy');
	expect(mocks.showSettingsSection).not.toHaveBeenCalled();
});
