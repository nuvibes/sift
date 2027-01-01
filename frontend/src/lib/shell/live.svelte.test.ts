import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { LiveFeed, liveWords, nextStep } from './live.svelte';
import { ApiError } from '$lib/api/client';
import {
	arrivals,
	assetState,
	downloadChanges,
	jobChanges,
	jobEnds,
	libraryChanges,
	mine,
	settingChanges
} from '$lib/library/changes.svelte';
import { glanceOf } from '$lib/jobs/testing-records';
import { imports } from '$lib/library/imports.svelte';
import type { components } from '$lib/api/schema';

const answers = vi.hoisted(() => ({ marker: '5', fail: null as unknown }));

vi.mock('$lib/api/client', async (original) => {
	const real = (await original()) as Record<string, unknown>;
	return {
		...real,
		api: {
			get: async () => {
				if (answers.fail) throw answers.fail;
				return { about: [], marker: answers.marker, opinions: [], more_opinions: false };
			}
		}
	};
});

type LiveState = components['schemas']['LiveState'];

function said(about: LiveState['about'], marker = '7', extra: Partial<LiveState> = {}): LiveState {
	return { about, marker, opinions: [], more_opinions: false, commands: [], queue: null, ...extra };
}

let feed: LiveFeed;

beforeEach(() => {
	feed = new LiveFeed();
});

describe('what a message does', () => {
	it('rings the bell every scoped screen is already listening to', () => {
		const before = libraryChanges.generation;

		feed.apply(said(['library']));

		expect(libraryChanges.generation).toBe(before + 1);
	});

	it('brings what every page draws of the queue with the bell that says it moved', () => {
		const heard = jobChanges.generation;
		feed.apply(said(['jobs'], '7', { queue: glanceOf({ working: 4, arriving: 2 }) }));
		expect([imports.working, imports.busy]).toEqual([4, 2]);
		expect(jobChanges.generation).toBe(heard + 1);
		feed.apply(said(['jobs']));
		expect([imports.working, jobChanges.generation]).toEqual([4, heard + 2]);
		imports.stop();
	});

	it('tells the same screens apart when something was taken from this account', () => {
		const { generation, takings } = libraryChanges;

		feed.apply(said(['library']));
		expect(libraryChanges.takings, 'an ordinary change was told as a taking').toBe(takings);
		feed.apply(said(['library', 'taken']));

		expect(libraryChanges.takings).toBe(takings + 1);
		expect(libraryChanges.generation).toBeGreaterThan(generation + 1);
	});

	it('says nothing to anybody when nothing moved', () => {
		const before = libraryChanges.generation;

		feed.apply(said([]));

		expect(libraryChanges.generation).toBe(before);
	});

	it('remembers where this account now stands', () => {
		feed.apply(said(['library'], '12'));

		expect(feed.marker).toBe('12');
	});

	it('remembers it even when there was nothing to be told', () => {
		feed.apply(said([], '12'));

		expect(feed.marker).toBe('12');
	});
});

describe('each subject reaching what it is for', () => {
	it('rings the bell the settings screens and the stores that act on a preference watch', () => {
		const before = settingChanges.generation;

		feed.apply(said(['settings']));

		expect(settingChanges.generation).toBe(before + 1);
	});

	it('rings the bell of a task that ended, and not the one the whole queue moves', () => {
		const { generation: moved } = jobChanges;
		const { generation: ended } = jobEnds;

		feed.apply(said(['ended']));

		expect(jobEnds.generation).toBe(ended + 1);
		expect(jobChanges.generation).toBe(moved);
	});

	it("rings the bell for a list that is this account's own", () => {
		const before = mine.generation;

		feed.apply(said(['mine']));

		expect(mine.generation).toBe(before + 1);
	});

	it('applies what this account thinks of a file WITHOUT making any screen re-read', () => {
		const walls = libraryChanges.generation;
		const files = arrivals.generation;
		const seen = assetState.generation;

		feed.apply(
			said(['opinions'], '7', {
				opinions: [
					{ asset_id: 'a1', favorite: true, rating: 4, views: 2, pinned: false, o_count: 0 }
				]
			})
		);

		expect(assetState.generation).toBe(seen + 1);
		expect(assetState.last).toMatchObject({ asset_id: 'a1', rating: 4, views: 2 });
		expect(libraryChanges.generation).toBe(walls);
		expect(arrivals.generation).toBe(files);
	});

	it('asks the screens to re-read when more were written than a message carries', () => {
		const files = arrivals.generation;

		feed.apply(said(['opinions'], '7', { opinions: [], more_opinions: true }));

		expect(arrivals.generation).toBe(files + 1);
	});

	it('ignores a subject it has never heard of rather than dying on it', () => {
		const before = libraryChanges.generation;

		expect(() =>
			feed.apply(said(['library', 'something-later'] as LiveState['about']))
		).not.toThrow();

		expect(libraryChanges.generation).toBe(before + 1);
	});
});

describe('a connection that has gone away', () => {
	it('asks whether it may when it was refused mid-stream', () => {
		expect(nextStep(1008, true)).toBe('ask-whether');
		expect(nextStep(1008, false)).toBe('ask-whether');
	});

	it('comes back when it worked and then stopped', () => {
		expect(nextStep(1006, true)).toBe('come-back');
		expect(nextStep(1001, true)).toBe('come-back');
	});

	it('comes back when it could not keep up', () => {
		expect(nextStep(1013, false)).toBe('come-back');
	});

	it('asks whether it is allowed at all when the close says nothing', () => {
		// quirk: A browser reports 1006 for a refused WebSocket handshake and for a dropped network alike
		expect(nextStep(1006, false)).toBe('ask-whether');
	});
});

class FakeSocket {
	static made: FakeSocket[] = [];
	onopen: (() => void) | null = null;
	onclose: ((event: { code: number }) => void) | null = null;
	onmessage: ((event: { data: string }) => void) | null = null;
	closed = false;

	constructor(readonly url: string) {
		FakeSocket.made.push(this);
	}

	close(): void {
		this.closed = true;
	}

	dropAfterOpening(): void {
		this.onopen?.();
		this.onclose?.({ code: 1006 });
	}

	failToOpen(): void {
		this.onclose?.({ code: 1006 });
	}
}

describe('what it holds while it is away', () => {
	beforeEach(() => {
		FakeSocket.made = [];
		answers.marker = '5';
		answers.fail = null;
		vi.stubGlobal('WebSocket', FakeSocket);
		vi.useFakeTimers();
	});

	afterEach(() => {
		vi.useRealTimers();
		vi.unstubAllGlobals();
	});

	async function started(): Promise<LiveFeed> {
		const feed = new LiveFeed();
		feed.start();
		await vi.waitFor(() => expect(FakeSocket.made.length).toBe(1));
		return feed;
	}

	it('starts from where the account stands, so a change between the page and the connection is caught', async () => {
		await started();

		expect(FakeSocket.made[0].url).toContain('since=5');
	});

	it('**keeps the mark it was last told, even when asking whether it is still allowed**', async () => {
		const feed = await started();
		expect(feed.marker).toBe('5');

		answers.marker = '9';
		FakeSocket.made[0].failToOpen();
		await vi.waitFor(() => expect(feed.marker).toBe('5'));

		await vi.advanceTimersByTimeAsync(2500);
		await vi.waitFor(() => expect(FakeSocket.made.length).toBe(2));
		expect(FakeSocket.made[1].url).toContain('since=5');
	});

	it('keeps it through an ordinary drop as well', async () => {
		const feed = await started();
		answers.marker = '9';

		FakeSocket.made[0].dropAfterOpening();
		await vi.advanceTimersByTimeAsync(2500);

		await vi.waitFor(() => expect(FakeSocket.made.length).toBe(2));
		expect(FakeSocket.made[1].url).toContain('since=5');
	});

	it('moves the mark on only when the server actually says something', async () => {
		const feed = await started();

		FakeSocket.made[0].onopen?.();
		FakeSocket.made[0].onmessage?.({ data: JSON.stringify({ about: ['library'], marker: '9' }) });

		expect(feed.marker).toBe('9');
	});

	it('gives up quietly when it is told it may not', async () => {
		await started();
		answers.fail = new ApiError(401, 'Sign in first.');

		FakeSocket.made[0].onopen?.();
		FakeSocket.made[0].onclose?.({ code: 1008 });
		await vi.advanceTimersByTimeAsync(5000);

		expect(FakeSocket.made.length).toBe(1);
	});

	it('connects again when the read still says yes after a 1008', async () => {
		const feed = await started();

		FakeSocket.made[0].onopen?.();
		FakeSocket.made[0].onclose?.({ code: 1008 });
		await vi.advanceTimersByTimeAsync(2500);

		await vi.waitFor(() => expect(FakeSocket.made.length).toBe(2));
		expect(feed.standing).not.toBe('stopped');
	});

	it('waits properly when the account already holds every connection it may', async () => {
		const feed = await started();
		answers.fail = new ApiError(429, 'too many live connections are open for this account');

		FakeSocket.made[0].failToOpen();

		await vi.advanceTimersByTimeAsync(5000);
		expect(FakeSocket.made.length, 'it did not come straight back').toBe(1);

		answers.fail = null;
		await vi.advanceTimersByTimeAsync(30_000);
		await vi.waitFor(() => expect(FakeSocket.made.length, 'and it did come back').toBe(2));
	});

	it('does not open a socket at all when the read has already said so', async () => {
		answers.fail = new ApiError(429, 'too many live connections are open for this account');

		const feed = new LiveFeed();
		feed.start();
		await vi.advanceTimersByTimeAsync(5000);

		expect(FakeSocket.made.length, 'nothing was opened').toBe(0);

		answers.fail = null;
		await vi.advanceTimersByTimeAsync(30_000);
		await vi.waitFor(() => expect(FakeSocket.made.length, 'until the cap cleared').toBe(1));
	});
});

describe('what the screen is told about the connection itself', () => {
	it('says nothing at all while the first connection is being made', () => {
		expect(liveWords('opening')).toBe('');
		expect(liveWords('live')).toBe('');
	});

	it('names the cap in words that say what to do about it', () => {
		expect(liveWords('full')).toBe(
			'Live updates are paused because you have too many Sift windows open'
		);
	});

	it('says it is coming back, and says when it is not', () => {
		expect(liveWords('reconnecting')).toBe('Reconnecting\u2026');
		expect(liveWords('stopped')).toBe('Live updates stopped. Reload the page to see changes');
	});
});

describe('where this browser stands', () => {
	beforeEach(() => {
		FakeSocket.made = [];
		answers.marker = '5';
		answers.fail = null;
		vi.stubGlobal('WebSocket', FakeSocket);
		vi.useFakeTimers();
	});

	afterEach(() => {
		vi.useRealTimers();
		vi.unstubAllGlobals();
	});

	async function started(): Promise<LiveFeed> {
		const feed = new LiveFeed();
		feed.start();
		await vi.waitFor(() => expect(FakeSocket.made.length).toBe(1));
		return feed;
	}

	it('is live once the connection opens, and says nothing while it is', async () => {
		const feed = await started();

		FakeSocket.made[0].onopen?.();

		expect(feed.standing).toBe('live');
		expect(liveWords(feed.standing)).toBe('');
	});

	it('**says the account is at the cap rather than going quiet**', async () => {
		answers.fail = new ApiError(429, 'too many live connections are open for this account');

		const feed = new LiveFeed();
		feed.start();
		await vi.advanceTimersByTimeAsync(100);

		expect(feed.standing).toBe('full');
		expect(liveWords(feed.standing)).toBe(
			'Live updates are paused because you have too many Sift windows open'
		);
	});

	it('says it is coming back after an ordinary drop', async () => {
		const feed = await started();

		FakeSocket.made[0].dropAfterOpening();

		expect(feed.standing).toBe('reconnecting');
	});

	it('says live updates are off when it was told plainly that it may not', async () => {
		const feed = await started();
		answers.fail = new ApiError(401, 'Sign in first.');

		FakeSocket.made[0].onclose?.({ code: 1008 });

		await vi.waitFor(() => expect(feed.standing).toBe('stopped'));
		expect(liveWords(feed.standing)).toBe('Live updates stopped. Reload the page to see changes');
	});
});

describe('the wall while there is no connection', () => {
	beforeEach(() => {
		FakeSocket.made = [];
		answers.marker = '5';
		answers.fail = null;
		vi.stubGlobal('WebSocket', FakeSocket);
		vi.useFakeTimers();
	});

	afterEach(() => {
		vi.useRealTimers();
		vi.unstubAllGlobals();
	});

	it('**asks every screen to re-read on a slow timer, so nothing freezes**', async () => {
		answers.fail = new ApiError(429, 'too many live connections are open for this account');
		const feed = new LiveFeed();
		const before = {
			library: libraryChanges.generation,
			files: arrivals.generation,
			jobs: jobChanges.generation,
			downloads: downloadChanges.generation,
			settings: settingChanges.generation,
			mine: mine.generation
		};

		feed.start();
		await vi.advanceTimersByTimeAsync(31_000);

		expect(libraryChanges.generation).toBeGreaterThan(before.library);
		expect(arrivals.generation).toBeGreaterThan(before.files);
		expect(jobChanges.generation).toBeGreaterThan(before.jobs);
		expect(downloadChanges.generation).toBeGreaterThan(before.downloads);
		expect(settingChanges.generation).toBeGreaterThan(before.settings);
		expect(mine.generation).toBeGreaterThan(before.mine);
		feed.stop();
	});

	it('does nothing at all while the connection is open', async () => {
		const feed = new LiveFeed();
		feed.start();
		await vi.waitFor(() => expect(FakeSocket.made.length).toBe(1));
		FakeSocket.made[0].onopen?.();
		const before = arrivals.generation;

		await vi.advanceTimersByTimeAsync(120_000);

		expect(arrivals.generation).toBe(before);
		feed.stop();
	});

	it('stops when the feed does, so signing out leaves no timer behind', async () => {
		answers.fail = new ApiError(429, 'too many live connections are open for this account');
		const feed = new LiveFeed();
		feed.start();
		await vi.advanceTimersByTimeAsync(31_000);
		feed.stop();
		const before = arrivals.generation;

		await vi.advanceTimersByTimeAsync(120_000);

		expect(arrivals.generation).toBe(before);
	});
});
