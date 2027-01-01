import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const navigation = vi.hoisted(() => ({
	arrived: [] as ((detail: { from: unknown; to: unknown }) => void)[]
}));

vi.mock('$app/navigation', () => ({
	afterNavigate: (callback: (detail: { from: unknown; to: unknown }) => void) => {
		navigation.arrived.push(callback);
	},
	goto: vi.fn()
}));
vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	return {
		navigating: {
			to: null,
			from: null,
			type: null,
			complete: null,
			delta: null,
			willUnload: false
		},
		page: reactiveProps({ url: new URL('http://localhost/browse'), state: {} })
	};
});
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string) =>
			path === '/search/suggest'
				? { token: null, filters: [], matches: [], recent: [], replace_from: 0, for_query: '' }
				: { text: '', clauses: [], terms: {}, problems: [] }
		),
		del: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
}));
vi.mock('$lib/search/semantic.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/search/semantic.svelte')>()),
	semanticAvailable: async () => ({ available: false, why: 'off' })
}));
vi.mock('$lib/shell/motion.svelte', () => ({
	arrive: () => ({ duration: 0, css: () => '' }),
	veil: () => ({ duration: 0, css: () => '' }),
	motion: { reduced: true, duration: (ms: number) => ms }
}));

import { page } from '$app/state';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import SearchOverlay from './SearchOverlay.svelte';

let host: HTMLElement;
let standing: ReturnType<typeof mount> | null = null;

beforeEach(() => {
	navigation.arrived = [];
});

afterEach(() => {
	if (standing) unmount(standing);
	standing = null;
	page.state = {};
	host?.remove();
	document.body.innerHTML = '';
});

function render() {
	host = document.createElement('div');
	document.body.append(host);
	standing = mount(SearchOverlay, { target: host });
	flushSync();
}

const sheet = () => document.querySelector('[role="dialog"][aria-label="Search"]');

function press(key: string, options: KeyboardEventInit = {}) {
	const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true, ...options });
	(options.view ? document.body : window).dispatchEvent(event);
	flushSync();
	return event;
}

function navigate(from: string, to: string) {
	for (const arrived of navigation.arrived)
		arrived({ from: { url: new URL(from) }, to: { url: new URL(to) } });
	flushSync();
}

async function opened() {
	render();
	press('f', { ctrlKey: true });
	await Promise.resolve();
	flushSync();
}

describe('opening it', () => {
	it('is not there until it is asked for', () => {
		render();

		expect(sheet()).toBeNull();
	});

	it('opens on Ctrl-F', async () => {
		await opened();

		expect(sheet()).not.toBeNull();
	});

	it('takes the keystroke off the browser, which is the whole trade', () => {
		render();

		const event = press('f', { ctrlKey: true });

		expect(event.defaultPrevented).toBe(true);
	});

	it('leaves Ctrl-Shift-F and plain F alone', () => {
		render();

		press('f');
		press('f', { ctrlKey: true, shiftKey: true });

		expect(sheet()).toBeNull();
	});

	it('does not fire while somebody is typing into a field', () => {
		render();
		const field = document.createElement('input');
		document.body.append(field);

		field.dispatchEvent(
			new KeyboardEvent('keydown', { key: 'f', ctrlKey: true, bubbles: true, cancelable: true })
		);
		flushSync();

		expect(sheet()).toBeNull();
	});
});

describe('closing it', () => {
	async function closed() {
		await vi.waitFor(() => expect(sheet()).toBeNull());
	}

	it('shuts when Settings opens over it, so the next Escape is the one Settings hears', async () => {
		await opened();

		page.state = { settings: 'semantic' };
		flushSync();

		await closed();
	});

	async function stillOpen() {
		await new Promise((settle) => setTimeout(settle, 20));
		flushSync();
		expect(sheet()).not.toBeNull();
	}

	it('one press of Escape is enough', async () => {
		await opened();

		press('Escape');

		await closed();
	});

	it('shuts when a search takes you to another screen', async () => {
		await opened();

		navigate('http://localhost/browse', 'http://localhost/search?q=dog');

		await closed();
	});

	it('shuts when the words change on the same screen', async () => {
		await opened();

		navigate('http://localhost/search?q=dog', 'http://localhost/search?q=cat');

		await closed();
	});

	it('STAYS OPEN when only the ordering changed', async () => {
		await opened();

		navigate('http://localhost/search?q=dog', 'http://localhost/search?q=dog&sort=similarity');

		await stillOpen();
	});

	it('stays open when the ordering is taken back off again', async () => {
		await opened();

		navigate('http://localhost/search?q=dog&sort=similarity', 'http://localhost/search?q=dog');

		await stillOpen();
	});

	it('shuts when the screen changes even though the words did not', async () => {
		await opened();

		navigate('http://localhost/search?q=dog', 'http://localhost/browse?q=dog');

		await closed();
	});

	it('shuts on a navigation the router cannot name a starting point for', async () => {
		await opened();

		for (const arrived of navigation.arrived)
			arrived({ from: null, to: { url: new URL('http://localhost/search?q=dog') } });
		flushSync();

		await closed();
	});
});

it('shuts on a phone when the same words are asked again, which is a search back to its files', async () => {
	phoneWidth.yes = true;
	try {
		await opened();
		navigate('http://localhost/browse?q=beach', 'http://localhost/browse?q=beach');
		await vi.waitFor(() => expect(sheet()).toBeNull());
	} finally {
		phoneWidth.yes = false;
	}
});
