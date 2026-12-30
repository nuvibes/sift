/* The bells a message rings, one subject at a time, and a feed that starts without knowing where
 * this account stands. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
	arrivals,
	downloadChanges,
	jobChanges,
	libraryChanges,
	messageChanges,
	mine,
	sameMusicChanges,
	screenChanges,
	settingChanges
} from '$lib/library/changes.svelte';
import { screenOffer } from '$lib/remote/offer.svelte';
import { LiveFeed } from './live.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get }
}));

type Message = Parameters<LiveFeed['apply']>[0];

const message = (over: Partial<Message>): Message => ({
	about: [],
	marker: '7',
	opinions: [],
	more_opinions: false,
	commands: [],
	queue: null,
	...over
});

const BELLS = {
	library: libraryChanges,
	arrivals,
	jobs: jobChanges,
	downloads: downloadChanges,
	settings: settingChanges,
	mine,
	screens: screenChanges,
	same_music: sameMusicChanges,
	messages: messageChanges
};

const rung = () => Object.values(BELLS).map((bell) => bell.generation);

describe('a message about one subject', () => {
	it.each(Object.keys(BELLS) as (keyof typeof BELLS)[])(
		'rings the bell of %s once, and no other',
		(subject) => {
			const before = rung();

			new LiveFeed().apply(message({ about: [subject] }));

			const moved = rung().map((now, at) => now - before[at]);
			expect(moved).toEqual(Object.keys(BELLS).map((one) => (one === subject ? 1 : 0)));
		}
	);

	it("hands a phone's commands to the screen they are for, and rings nothing", () => {
		const receive = vi.spyOn(screenOffer, 'receive').mockImplementation(() => {});
		const commands = [{ id: 'c1' }] as unknown as Message['commands'];
		const before = rung();

		new LiveFeed().apply(message({ about: ['remote'], commands }));

		expect(receive.mock.calls).toEqual([[commands]]);
		expect(rung()).toEqual(before);
		receive.mockRestore();
	});
});

describe('a feed that could not ask where the account stands', () => {
	const opened: string[] = [];

	beforeEach(() => {
		opened.length = 0;
		vi.stubGlobal(
			'WebSocket',
			class {
				onclose: (() => void) | null = null;
				onmessage: (() => void) | null = null;
				constructor(address: string) {
					opened.push(address);
				}
				close() {}
			}
		);
	});

	afterEach(() => {
		vi.unstubAllGlobals();
		vi.resetAllMocks();
	});

	it('connects all the same, claiming to have seen nothing', async () => {
		mocks.get.mockRejectedValue(new TypeError('Failed to fetch'));
		const feed = new LiveFeed();

		feed.start();
		await vi.waitFor(() => expect(opened).toHaveLength(1));

		const address = new URL(opened[0]);
		expect(address.protocol).toBe('ws:');
		expect(address.pathname).toBe('/api/live/stream');
		expect(address.searchParams.has('since')).toBe(false);
		expect(feed.marker).toBeNull();
		feed.stop();
	});
});
