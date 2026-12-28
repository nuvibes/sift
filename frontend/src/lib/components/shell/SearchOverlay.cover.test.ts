import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

type Arrived = (detail: { from: { url: URL } | null; to: { url: URL } | null }) => void;

/* The box in the sheet registers a callback of its own, so every one is kept. */
const navigation = vi.hoisted(() => ({ arrived: [] as unknown[] }));

vi.mock('$app/navigation', () => ({
	afterNavigate: (callback: unknown) => navigation.arrived.push(callback),
	goto: vi.fn()
}));
vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	return {
		navigating: { to: null },
		page: reactiveProps({ url: new URL('http://localhost/browse'), state: {} })
	};
});
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string) =>
			path === '/search/suggest'
				? { token: null, filters: [], matches: [], recent: [], replace_from: 0, for_query: '' }
				: { text: '', clauses: [], terms: {}, problems: [] }
		)
	},
	ApiError: class extends Error {}
}));
vi.mock('$lib/search/semantic.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/search/semantic.svelte')>()),
	semanticAvailable: async () => ({ available: false, why: 'off' })
}));
/* Instant, so a sheet still fading out is not read as one that stayed. */
vi.mock('$lib/shell/motion.svelte', () => ({
	arrive: () => ({ duration: 0, css: () => '' }),
	veil: () => ({ duration: 0, css: () => '' }),
	motion: { reduced: true, duration: (ms: number) => ms }
}));

import { searchBox } from '$lib/search/search.svelte';
import { hasCloseWatcher, pressBack } from '$lib/shell/close-watcher.fixtures';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import SearchOverlay from './SearchOverlay.svelte';

let host: HTMLElement;
let standing: ReturnType<typeof mount> | null = null;

function render(): void {
	standing = mount(SearchOverlay, { target: host });
	flushSync();
}

async function settle(): Promise<void> {
	flushSync();
	await tick();
	flushSync();
}

const sheet = () => document.querySelector('[role="dialog"][aria-label="Search"]');

function searchesFrom(before: string, after: string): void {
	for (const arrived of navigation.arrived as Arrived[]) {
		arrived({
			from: { url: new URL(before, 'http://localhost') },
			to: { url: new URL(after, 'http://localhost') }
		});
	}
	flushSync();
}

beforeEach(() => {
	navigation.arrived = [];
	searchBox.sheetWanted = 0;
	searchBox.switching = false;
	host = document.body.appendChild(document.createElement('div'));
	render();
});

afterEach(() => {
	if (standing) void unmount(standing);
	standing = null;
	document.body.innerHTML = '';
	vi.clearAllMocks();
});

describe('asked for by the hint on the search bar', () => {
	it('opens with the caret in its box, and opens again for a second press', async () => {
		expect(sheet()).toBeNull();

		searchBox.askForSheet();
		await settle();
		expect(sheet()).not.toBeNull();
		expect(document.activeElement).toBe(sheet()!.querySelector('input'));
		expect(searchBox.sheetOpen).toBe(true);

		window.dispatchEvent(new KeyboardEvent('keydown', { key: 'Escape' }));
		await vi.waitFor(() => expect(sheet()).toBeNull());
		expect(searchBox.sheetOpen).toBe(false);

		searchBox.askForSheet();
		await settle();
		expect(sheet()).not.toBeNull();
	});
});

describe('changing how to search', () => {
	it('keeps the sheet for that one navigation, and shuts it on the next search', async () => {
		searchBox.askForSheet();
		await settle();

		searchBox.switching = true;
		searchesFrom('/browse', '/browse?q=dog');
		await settle();
		expect(sheet()).not.toBeNull();
		expect(searchBox.switching).toBe(false);

		searchesFrom('/browse?q=dog', '/browse?q=cat');
		await vi.waitFor(() => expect(sheet()).toBeNull());
	});
});

describe('a phone', () => {
	it('closes the search on Back', async () => {
		phoneWidth.yes = true;
		hasCloseWatcher();
		try {
			searchBox.sheetWanted += 1;
			await settle();
			expect(sheet()).not.toBeNull();
			expect(pressBack()).toBe(true);
			await vi.waitFor(() => {
				flushSync();
				expect(sheet()).toBeNull();
			});
		} finally {
			phoneWidth.yes = false;
			vi.unstubAllGlobals();
		}
	});
});
