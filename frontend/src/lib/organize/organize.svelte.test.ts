/* The board, held between visits, and the one request two callers share. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { Held, decided, undoneLine, type Board, type Undone } from '$lib/organize/organize.svelte';
import { toasts } from '$lib/shell/toasts.svelte';

vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(), post: vi.fn(), put: vi.fn(), del: vi.fn() }
}));

const mocked = vi.mocked(api);

/** A board told apart by its one queue's count: a distinct number per answer. */
function aBoard(count: number): Board {
	return { queues: [{ name: 'folders', count } as Board['queues'][number]] };
}

/** An answer this test decides when to give, so two calls can be in flight at the same time. */
function held(value: Board) {
	let settle: (answer: Board) => void = () => {};
	const promise = new Promise<Board>((resolve) => (settle = resolve));
	return { promise, give: () => settle(value) };
}

beforeEach(() => {
	vi.clearAllMocks();
});

describe('the held board', () => {
	it('answers a screen and its header with ONE request', async () => {
		const first = held(aBoard(1));
		mocked.get.mockReturnValueOnce(first.promise);
		const store = new Held();

		const screen = store.refresh();
		const header = store.ensure();
		first.give();
		await Promise.all([screen, header]);

		expect(mocked.get).toHaveBeenCalledTimes(1);
		expect(mocked.get).toHaveBeenCalledWith('/workbench');
		expect(store.found?.queues[0]?.count).toBe(1);
	});

	it('asks again for a refresh made while another refresh is in flight', async () => {
		const first = held(aBoard(2));
		const second = held(aBoard(3));
		mocked.get.mockReturnValueOnce(first.promise).mockReturnValueOnce(second.promise);
		const store = new Held();

		const one = store.refresh();
		const two = store.refresh();
		first.give();
		second.give();

		expect(await one).toEqual(aBoard(2));
		expect(await two).toEqual(aBoard(3));
		expect(mocked.get).toHaveBeenCalledTimes(2);
	});

	it('says no figure a decision has moved until it is counted again, and keeps the rest', async () => {
		const queue = (name: string, count: number, group: string | null) =>
			({ name, count, group }) as Board['queues'][number];
		const store = new Held();
		store.found = {
			queues: [
				queue('folders', 1, null),
				queue('faces-to-name', 4, 'faces'),
				queue('discarded-faces', 1, 'faces')
			]
		};
		const counts = () => store.found?.queues.map((one) => one.count);
		const fresh = held({
			queues: [queue('faces-to-name', 5, 'faces'), queue('discarded-faces', 0, 'faces')]
		});
		mocked.get.mockReturnValueOnce(fresh.promise);

		const counted = store.recount('faces-to-name');
		expect(counts()).toEqual([1, null, null]);
		fresh.give();
		await counted;
		expect(counts()).toEqual([1, 5, 0]);
		expect(mocked.get).toHaveBeenCalledWith('/workbench', {
			query: { only: ['faces-to-name', 'discarded-faces'] }
		});

		mocked.get.mockRejectedValueOnce(new Error('offline'));
		await store.recount('faces-to-name');
		expect(counts()).toEqual([1, null, null]);
	});

	it('asks again for the queues a screen draws, and leaves the rest as held', async () => {
		const queue = (name: string, count: number) => ({ name, count }) as Board['queues'][number];
		mocked.get
			.mockResolvedValueOnce({
				queues: [queue('folders', 1), queue('duplicates', 2), queue('copies', 3)]
			})
			.mockResolvedValueOnce({ queues: [queue('duplicates', 5)] });
		const store = new Held();
		await store.refresh();

		const after = await store.refreshOnly(['duplicates', 'copies']);

		expect(mocked.get).toHaveBeenLastCalledWith('/workbench', {
			query: { only: ['duplicates', 'copies'] }
		});
		expect(after.queues.map((one) => [one.name, one.count])).toEqual([
			['folders', 1],
			['duplicates', 5]
		]);
		expect(store.found).toEqual(after);
	});

	it('asks for the whole board when a queue it was asked about is new on the board', async () => {
		/* A merge keeps only the queues already held, so a pile that has just become available
		   would never appear, and its own page would say no queue has that name. */
		const queue = (name: string, count: number) => ({ name, count }) as Board['queues'][number];
		const whole = { queues: [queue('folders', 1), queue('sites', 2)] };
		mocked.get
			.mockResolvedValueOnce({ queues: [queue('folders', 1)] })
			.mockResolvedValueOnce({ queues: [queue('sites', 2)] })
			.mockResolvedValueOnce(whole);
		const store = new Held();
		await store.refresh();

		const after = await store.refreshOnly(['sites']);

		expect(mocked.get).toHaveBeenLastCalledWith('/workbench');
		expect(after).toEqual(whole);
		expect(store.found).toEqual(whole);
	});

	it('asks for the whole board when none is held yet', async () => {
		mocked.get.mockResolvedValueOnce(aBoard(4));
		const store = new Held();

		await store.refreshOnly(['duplicates']);

		expect(mocked.get).toHaveBeenCalledWith('/workbench');
		expect(store.found).toEqual(aBoard(4));
	});

	it('does not ask at all once the board is here', async () => {
		mocked.get.mockResolvedValueOnce(aBoard(1));
		const store = new Held();
		await store.refresh();

		await store.ensure();

		expect(mocked.get).toHaveBeenCalledTimes(1);
	});

	it('asks again on the next ensure when the shared request failed', async () => {
		mocked.get.mockRejectedValueOnce(new Error('away')).mockResolvedValueOnce(aBoard(1));
		const store = new Held();

		await store.ensure();
		expect(store.found).toBeNull();

		await store.ensure();
		expect(mocked.get).toHaveBeenCalledTimes(2);
		expect(store.found?.queues[0]?.count).toBe(1);
	});

	it('leaves a refusal to the screen that asked for a refresh', async () => {
		mocked.get.mockRejectedValueOnce(new Error('away'));
		const store = new Held();

		await expect(store.refresh()).rejects.toThrow('away');
	});
});

describe('the cards still being counted', () => {
	type Q = Board['queues'][number];
	const pile = (name: string, count: number | null, over: Partial<Q> = {}) =>
		({
			name,
			count,
			settled: count !== null,
			pending: true,
			band: 'decision',
			group: null,
			...over
		}) as Q;

	/** Answers this test gives by hand: the whole board, or one card's own `only` ask. */
	function asks() {
		const waiting = new Map<string, ReturnType<typeof held>>();
		mocked.get.mockImplementation(((_path: string, options?: { query?: { only?: string[] } }) => {
			const key = options?.query?.only?.join(',') ?? '*';
			const one = waiting.get(key);
			if (!one) throw new Error(`not answered here: ${key}`);
			return one.promise;
		}) as never);
		return {
			answer(key: string, value: Board) {
				waiting.set(key, held(value));
				return waiting.get(key) as ReturnType<typeof held>;
			},
			fail(key: string) {
				let refuse: (why: Error) => void = () => {};
				const promise = new Promise<Board>((_done, no) => (refuse = no));
				waiting.set(key, { promise, give: () => refuse(new Error('away')) });
				return waiting.get(key) as ReturnType<typeof held>;
			}
		};
	}

	const landed = () => new Promise((done) => setTimeout(done, 0));
	const counts = (store: Held) => store.found?.queues.map((one) => [one.name, one.count]);

	it('answers with the board immediately, then fills each late card from its own request', async () => {
		const server = asks();
		const whole = server.answer('*', { queues: [pile('a', null), pile('b', null), pile('c', 3)] });
		const a = server.fail('a');
		const b = server.answer('b', { queues: [pile('b', 5)] });
		const store = new Held();

		const refreshed = store.refresh();
		whole.give();
		await refreshed;
		expect(counts(store)).toEqual([
			['a', null],
			['b', null],
			['c', 3]
		]);
		expect(mocked.get).toHaveBeenCalledWith('/workbench', { query: { only: ['a'] } });
		expect(mocked.get).toHaveBeenCalledWith('/workbench', { query: { only: ['b'] } });

		b.give();
		await landed();
		expect(counts(store)).toEqual([
			['a', null],
			['b', 5],
			['c', 3]
		]);

		a.give();
		await landed();
		expect(counts(store)).toEqual([
			['a', null],
			['b', 5],
			['c', 3]
		]);
	});

	it("asks once for a card's piles together, and only for the ones not settled", async () => {
		const server = asks();
		const whole = server.answer('*', {
			queues: [
				pile('duplicates', 4, { group: 'duplicates', settled: false }),
				pile('copies', null, { group: 'duplicates' }),
				pile('folders', 2)
			]
		});
		server.answer('duplicates,copies', { queues: [] });
		const store = new Held();

		const refreshed = store.refresh();
		whole.give();
		await refreshed;

		expect(mocked.get).toHaveBeenCalledTimes(2);
		expect(mocked.get).toHaveBeenLastCalledWith('/workbench', {
			query: { only: ['duplicates', 'copies'] }
		});
	});

	it('never sets back a pile a newer board already brought', async () => {
		const server = asks();
		const first = server.answer('*', { queues: [pile('a', null), pile('b', 1)] });
		const late = server.answer('a', { queues: [pile('a', 2)] });
		const store = new Held();
		const one = store.refresh();
		first.give();
		await one;

		const second = server.answer('*', { queues: [pile('a', 9), pile('b', 7)] });
		const two = store.refresh();
		second.give();
		await two;
		late.give();
		await landed();

		expect(counts(store)).toEqual([
			['a', 9],
			['b', 7]
		]);
	});
});

describe('what an undo toast says', () => {
	const whole = 'Undone';
	const none = 'There was nothing left to undo';

	it("says the caller's word when every act went back, and its other word when none did", () => {
		expect(
			undoneLine({ undone: true, put_back: 1, of: 1, said: null, pieces: [] }, whole, none)
		).toBe(whole);
		expect(
			undoneLine({ undone: false, put_back: 0, of: 1, said: null, pieces: [] }, whole, none)
		).toBe(none);
	});

	it("says the server's line, counts and reason, when a batch went back only in part", () => {
		const said = 'Put back 7 of 10 names. The others keep the names they have now.';
		expect(undoneLine({ undone: true, put_back: 7, of: 10, said, pieces: [] }, whole, none)).toBe(
			said
		);
	});

	it('says the line as its pieces where the server sent them, so a name is a link', () => {
		const pieces = [
			{ text: 'Sift kept ' },
			{ text: 'the garden', kind: 'photo_set', id: 's1' }
		] as Undone['pieces'];
		const answer = { undone: true, put_back: 1, of: 2, said: 'Sift kept the garden', pieces };
		expect(undoneLine(answer, whole, none)).toBe(pieces);
	});
});

describe('Undo on a press that wrote several decisions', () => {
	const show = vi.spyOn(toasts, 'show');
	const press = async () => {
		show.mock.calls[0][1]?.action?.run?.();
		await vi.waitFor(() => expect(show).toHaveBeenCalledTimes(2));
		return show.mock.calls[1][0];
	};

	it('is not offered where none was written', () => {
		decided('2 names cleared', []);
		expect(show.mock.calls[0][1]?.action).toBeUndefined();
	});

	it('counts the one that went back of several', async () => {
		mocked.post
			.mockResolvedValueOnce({ undone: false, put_back: 0, of: 1 })
			.mockResolvedValueOnce({ undone: true, put_back: 1, of: 1 });
		decided('2 names cleared', ['a', 'b']);
		expect(await press()).toBe('1 decision is undone');
	});

	it.each([
		[undefined, '2 decisions are undone'],
		[(count: number) => `${count} names are back on Ada`, '2 names are back on Ada']
	])('says how many went back, never "that decision"', async (back, says) => {
		mocked.post
			.mockResolvedValueOnce({ undone: true, put_back: 1, of: 1 })
			.mockResolvedValueOnce({ undone: false, put_back: 0, of: 1 })
			.mockResolvedValueOnce({ undone: true, put_back: 1, of: 1 });
		decided('3 names cleared', ['a', 'b', 'c'], { back });
		expect(await press()).toBe(says);
	});

	it('tries every one, and says so when one was refused', async () => {
		mocked.post
			.mockRejectedValueOnce(new Error('gone'))
			.mockResolvedValueOnce({ undone: true, put_back: 1, of: 1 });
		decided('2 names cleared', ['a', 'b']);
		expect(await press()).toBe("Sift couldn't undo that change");
		expect(mocked.post).toHaveBeenCalledTimes(2);
	});
});
