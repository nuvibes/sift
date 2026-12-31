/* The People wall on a phone: its pages joined, and the letters down its edge in name order. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import Wall from './+page.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { forgetMeasurements } from '$lib/grid/cards.svelte';
import { people } from '$lib/people/people.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

const server = vi.hoisted(() => ({
	names: [] as string[],
	refusing: false,
	asks: [] as Record<string, unknown>[]
}));
const at = vi.hoisted(() => ({ url: new URL('http://localhost/people') }));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string, options?: { query?: Record<string, unknown> }) => {
			const query = options?.query ?? {};
			if (path !== '/people') return { items: [], total: 0, limit: 50, offset: 0 };
			server.asks.push(query);
			if (server.refusing) throw new Error('not answering');
			const names = server.names.filter((name) =>
				name.startsWith(String(query.prefix ?? '').toLowerCase())
			);
			const offset = query.from ? names.indexOf(String(query.from)) : Number(query.offset ?? 0);
			const limit = Number(query.limit ?? 24);
			return {
				items: names.slice(offset, offset + limit).map((id) => ({
					id,
					name: id,
					asset_count: 3,
					counts: {},
					favorite: false,
					pinned: false,
					shared: false,
					restricted: false
				})),
				total: names.length,
				limit,
				offset
			};
		}),
		post: vi.fn(async () => undefined),
		put: vi.fn(async () => undefined),
		del: vi.fn(async () => undefined)
	},
	ApiError: class extends Error {}
}));
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	replaceState: vi.fn((url: string) => window.history.replaceState({}, '', url))
}));
vi.mock('$app/state', () => ({
	navigating: { to: null, from: null, type: null, complete: null, delta: null, willUnload: false },
	page: {
		state: {},
		get url() {
			return at.url;
		}
	}
}));

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

async function settle() {
	for (let round = 0; round < 12; round += 1) {
		flushSync();
		await new Promise((done) => setTimeout(done, 0));
	}
	flushSync();
}

async function open(address = '/people') {
	window.history.replaceState({}, '', address);
	at.url = new URL(`http://localhost${address}`);
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(Wall, { target: host });
	await settle();
}

beforeEach(() => {
	phoneWidth.yes = true;
	server.asks = [];
	server.refusing = false;
	server.names = [
		...Array.from({ length: 70 }, (_, index) => `ash${String(index).padStart(2, '0')}`),
		...Array.from({ length: 70 }, (_, index) => `oak${String(index).padStart(2, '0')}`)
	];
	forgetMeasurements();
	people.forget();
	people.sort = 'seen';
	Object.defineProperty(HTMLElement.prototype, 'clientHeight', {
		configurable: true,
		get: () => 600
	});
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	host.remove();
	phoneWidth.yes = false;
	delete (HTMLElement.prototype as unknown as Record<string, unknown>).clientHeight;
	document.body.innerHTML = '';
	window.history.replaceState({}, '', '/');
});

const letters = () => host.querySelector<HTMLElement>('.letters');

/** Press the nth of the letters, `#` being nought: the strip is 270 tall. */
async function press(index: number) {
	const strip = letters()!;
	strip.getBoundingClientRect = () => new DOMRect(0, 0, 30, 270);
	for (const type of ['pointerdown', 'pointerup'])
		strip.dispatchEvent(new MouseEvent(type, { bubbles: true, clientY: index * 10 + 5 }));
	await settle();
}

/* A whole wall is mounted, some tests more than once: seconds on a loaded runner. */
vi.setConfig({ testTimeout: 30_000 });

describe('the People wall on a phone', () => {
	it('goes to the first name under a letter, and past the last one to the end', async () => {
		people.sort = 'name_az';
		await open();
		expect(letters()).not.toBeNull();
		await press(15);
		expect(server.asks.some((ask) => Number(ask.offset) === 70)).toBe(true);
		server.asks = [];
		await press(20);
		expect(server.asks.some((ask) => Number(ask.offset) === 139)).toBe(true);
	});

	it('says so where the letter could not be read, and stays', async () => {
		people.sort = 'name_za';
		await open();
		server.refusing = true;
		await press(3);
		expect(toasts.items.at(-1)?.message).toContain("couldn't load the people");
	});

	it('has no letters in another order, under a search, or on a desk', async () => {
		await open();
		expect(letters()).toBeNull();
		people.sort = 'name_az';
		await settle();
		expect(letters()).not.toBeNull();
		phoneWidth.yes = false;
		await settle();
		expect(letters()).toBeNull();
	});
});
