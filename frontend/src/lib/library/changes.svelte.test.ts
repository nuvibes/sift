import { flushSync } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

/* The signal that reaches a grid the Library screen cannot. */

const del = vi.fn();
const post = vi.fn();
const get = vi.fn();
vi.mock('$lib/api/client', () => ({
	api: {
		del: (...args: unknown[]) => del(...args),
		post: (...args: unknown[]) => post(...args),
		get: (...args: unknown[]) => get(...args)
	},
	request: vi.fn(),
	ApiError: class ApiError extends Error {}
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));

const {
	asTheFeed,
	jobChanges,
	libraryChanges,
	recorded,
	RE_ASKED_EVERY_MS,
	TAKEN_EVERY_MS,
	WalkingPace,
	whenChanged,
	rereadOnHistoryChange,
	reloadOnLibraryChange,
	HeldNewcomers,
	HISTORY_SETTLE_MS
} = await import('./changes.svelte');
const { OwnChanges } = await import('./changes.svelte');
const { writeAnswered, writeSent } = await import('$lib/api/writes');
const { imports } = await import('./imports.svelte');
const { Library } = await import('./library.svelte');

function root(id = 'r1') {
	return {
		id,
		name: 'Videos',
		path: '/media/videos',
		kind: 'local' as const,
		vault: false,
		created_at: 0,
		reachable: true,
		presence: 'here' as const,
		cannot_write: null,
		still_hidden: 0,
		shared: false,
		restricted: false,
		shared_here: false,
		restricted_here: false,
		guests_off: false,
		still_hidden: 0,
		// Which disk it is on.
		machine: null,
		scanning: false
	};
}

beforeEach(() => {
	del.mockReset().mockResolvedValue(undefined);
	post.mockReset().mockResolvedValue(undefined);
	// load() asks for the folders then the roots; one object with both keys answers both calls.
	get.mockReset().mockResolvedValue({ folders: [], roots: [] });
	libraryChanges.generation = 0;
});

describe('the shared library-change signal', () => {
	it('bumps its number when told the shape changed', () => {
		const before = libraryChanges.generation;
		libraryChanges.changed();
		expect(libraryChanges.generation).toBe(before + 1);
	});

	it('is bumped when a folder is removed, so the grid re-reads', async () => {
		// A removed folder's tiles must leave the grid without a reload: removal enqueues no job,
		// so the grid has to be watching the shared signal rather than the Library instance.
		const library = new Library();
		const before = libraryChanges.generation;

		await library.removeRoot(root());

		expect(del).toHaveBeenCalledWith('/library/roots/r1');
		expect(libraryChanges.generation).toBe(before + 1);
	});
});

describe('a re-read at a walking pace', () => {
	beforeEach(() => {
		vi.useFakeTimers();
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	/** Follow a bell the way a screen does, in setup, which `$effect.root` stands in for. */
	function following(signal: typeof libraryChanges, pace: InstanceType<typeof WalkingPace>) {
		const stop = $effect.root(() => whenChanged(signal, pace));
		flushSync();
		return stop;
	}

	it('reads on the first bell, and once at the end of the window for the bells inside it', () => {
		const read = vi.fn();
		const pace = new WalkingPace(read);

		pace.bell();
		expect(read, 'the first bell after a quiet window waited').toHaveBeenCalledTimes(1);
		for (let second = 1; second < 10; second += 1) {
			vi.advanceTimersByTime(1000);
			pace.bell();
		}
		expect(read, 'a bell inside the window read again').toHaveBeenCalledTimes(1);
		vi.advanceTimersByTime(1000);
		expect(read, 'the bells inside the window were never read').toHaveBeenCalledTimes(2);
	});

	it('keeps an import ringing every second to a read in each ten seconds', () => {
		const read = vi.fn();
		const pace = new WalkingPace(read);
		for (let second = 0; second < 60; second += 1) {
			pace.bell();
			vi.advanceTimersByTime(1000);
		}
		// The minute's first second and the end of each window in it, the minute's end included.
		expect(read).toHaveBeenCalledTimes(60_000 / RE_ASKED_EVERY_MS + 1);
	});

	it('starts the window when the answer lands, and owes a bell rung while a read is out', async () => {
		let answer: () => void = () => undefined;
		const read = vi.fn(() => new Promise<void>((done) => (answer = done)));
		const pace = new WalkingPace(read);

		pace.bell();
		vi.advanceTimersByTime(30_000);
		pace.bell();
		expect(read, 'a second read went out beside the first').toHaveBeenCalledTimes(1);
		answer();
		await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS - 1);
		expect(read, 'the window ran from the ask, not the answer').toHaveBeenCalledTimes(1);
		await vi.advanceTimersByTimeAsync(1);
		expect(read, 'the bell rung while the read was out was dropped').toHaveBeenCalledTimes(2);
	});

	it('reads for something taken whatever the window, once a second, and keeps the pace after', () => {
		const read = vi.fn();
		const stop = following(libraryChanges, new WalkingPace(read));
		const ring = (one: 'changed' | 'taken') => {
			asTheFeed(() => libraryChanges[one]());
			flushSync();
		};
		ring('changed');
		ring('changed');
		expect(read).toHaveBeenCalledTimes(1);
		// Both words of one message are one read.
		asTheFeed(() => {
			libraryChanges.changed();
			libraryChanges.taken();
		});
		flushSync();
		expect(read, 'a taking waited behind the pace').toHaveBeenCalledTimes(2);
		for (let again = 0; again < 5; again += 1) {
			vi.advanceTimersByTime(100);
			ring('taken');
		}
		expect(read, 'takings together each read').toHaveBeenCalledTimes(2);
		vi.advanceTimersByTime(TAKEN_EVERY_MS - 500);
		expect(read, 'the takings within a second were never read').toHaveBeenCalledTimes(3);
		ring('changed');
		vi.advanceTimersByTime(RE_ASKED_EVERY_MS - 1);
		expect(read, 'a taking loosened the pace').toHaveBeenCalledTimes(3);
		vi.advanceTimersByTime(1);
		expect(read).toHaveBeenCalledTimes(4);
		stop();
	});

	it('reads for something taken beside a read still out, and never after its screen has gone', () => {
		const read = vi.fn(() => new Promise<void>(() => undefined));
		const pace = new WalkingPace(read);
		pace.bell();
		pace.taken();
		expect(read, 'the read out was held for one asked after').toHaveBeenCalledTimes(2);
		pace.taken();
		pace.stop();
		pace.taken();
		vi.advanceTimersByTime(RE_ASKED_EVERY_MS);
		expect(read).toHaveBeenCalledTimes(2);
	});

	it('waits two minutes for a read that never answers, and then reads for what came meanwhile', () => {
		const read = vi.fn(() => new Promise<void>(() => undefined));
		const pace = new WalkingPace(read);
		pace.bell();
		pace.bell();
		vi.advanceTimersByTime(120_000 - 1);
		expect(read).toHaveBeenCalledTimes(1);
		vi.advanceTimersByTime(1 + RE_ASKED_EVERY_MS);
		expect(read, 'the bell was held for ever').toHaveBeenCalledTimes(2);

		pace.taken();
		pace.taken();
		expect(read).toHaveBeenCalledTimes(3);
		vi.advanceTimersByTime(120_000);
		expect(read, 'the taking was held for ever').toHaveBeenCalledTimes(4);
		pace.stop();
		vi.advanceTimersByTime(300_000);
		expect(read).toHaveBeenCalledTimes(4);
	});

	it('counts a read that answers after its wait once', async () => {
		const answers: (() => void)[] = [];
		const read = vi.fn(() => new Promise<void>((done) => void answers.push(done)));
		const pace = new WalkingPace(read);
		pace.bell();
		await vi.advanceTimersByTimeAsync(120_000 + RE_ASKED_EVERY_MS);
		pace.bell();
		expect(read).toHaveBeenCalledTimes(2);
		answers[0]();
		await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS * 2);
		pace.bell();
		expect(read, 'the late answer was taken for the one still out').toHaveBeenCalledTimes(2);
	});

	it('tells a store that lives as long as the tab of something taken immediately', () => {
		const read = vi.fn();
		libraryChanges.subscribe(new WalkingPace(read));
		asTheFeed(() => libraryChanges.changed());
		asTheFeed(() => libraryChanges.taken());
		expect(read).toHaveBeenCalledTimes(2);
	});

	it("reads this tab's own write immediately, and the feed's at the pace", () => {
		const read = vi.fn();
		const stop = following(libraryChanges, new WalkingPace(read));

		asTheFeed(() => libraryChanges.changed());
		flushSync();
		asTheFeed(() => libraryChanges.changed());
		flushSync();
		expect(read, "the feed's second bell did not wait").toHaveBeenCalledTimes(1);

		libraryChanges.changed();
		flushSync();
		expect(read, 'a write of this tab waited behind the pace').toHaveBeenCalledTimes(2);
		stop();
	});

	it('reads nothing after its screen has gone, not even a bell owed by a read still out', async () => {
		let answer: () => void = () => undefined;
		const read = vi.fn(() => new Promise<void>((done) => (answer = done)));
		const stop = following(jobChanges, new WalkingPace(read));
		asTheFeed(() => jobChanges.changed());
		flushSync();
		asTheFeed(() => jobChanges.changed());
		flushSync();
		stop();
		answer();
		await vi.advanceTimersByTimeAsync(RE_ASKED_EVERY_MS * 2);
		expect(read).toHaveBeenCalledTimes(1);
	});

	it("reads the feed's echo of this tab's own write immediately", () => {
		// An hour ahead, so the answer it leaves behind is in the future of every later test.
		vi.setSystemTime(Date.now() + 3_600_000);
		const read = vi.fn();
		const stop = following(libraryChanges, new WalkingPace(read));
		asTheFeed(() => libraryChanges.changed());
		flushSync();

		const counted = writeSent();
		asTheFeed(() => libraryChanges.changed());
		flushSync();
		expect(read, 'the echo of a write still out waited behind the pace').toHaveBeenCalledTimes(2);
		writeAnswered(counted);
		asTheFeed(() => libraryChanges.changed());
		flushSync();
		expect(read, 'the echo just after the answer waited').toHaveBeenCalledTimes(3);

		vi.advanceTimersByTime(5000);
		asTheFeed(() => libraryChanges.changed());
		flushSync();
		expect(read, "somebody else's change later read immediately").toHaveBeenCalledTimes(3);
		stop();
	});

	it('paces a store that lives as long as the tab the same way', () => {
		const read = vi.fn();
		jobChanges.subscribe(new WalkingPace(read));
		asTheFeed(() => jobChanges.changed());
		asTheFeed(() => jobChanges.changed());
		expect(read).toHaveBeenCalledTimes(1);
		jobChanges.changed();
		expect(read, 'a write of this tab waited behind the pace').toHaveBeenCalledTimes(2);
	});
});

describe('a history thread re-reading itself', () => {
	/* Set up the way a history does it: inside a component's setup, which `$effect.root` stands
	   in for. */
	function watching(reread: () => void): () => void {
		const stop = $effect.root(() => {
			rereadOnHistoryChange(reread);
		});
		flushSync();
		return stop;
	}

	beforeEach(() => {
		vi.useFakeTimers();
	});

	afterEach(() => {
		vi.useRealTimers();
	});

	it('asks once for a burst of bells, after the settle window and not before', () => {
		// One press rings both (this tab's own `recorded`, then the server's announcement a beat
		// later), and a chunked bulk write rings once per chunk.
		const reread = vi.fn();
		const stop = watching(reread);

		recorded.changed();
		flushSync();
		libraryChanges.changed();
		flushSync();
		recorded.changed();
		flushSync();

		vi.advanceTimersByTime(HISTORY_SETTLE_MS - 1);
		expect(reread, 'asked before the window closed').not.toHaveBeenCalled();
		vi.advanceTimersByTime(1);
		expect(reread).toHaveBeenCalledTimes(1);
		stop();
	});

	it('asks for nothing on the first run, because the screen is loading anyway', () => {
		const reread = vi.fn();
		const stop = watching(reread);

		vi.advanceTimersByTime(HISTORY_SETTLE_MS * 4);
		expect(reread).not.toHaveBeenCalled();
		stop();
	});

	it('does not ask for itself after the thread has left the screen', () => {
		const reread = vi.fn();
		const stop = watching(reread);

		recorded.changed();
		flushSync();
		stop();

		vi.advanceTimersByTime(HISTORY_SETTLE_MS * 4);
		expect(reread).not.toHaveBeenCalled();
	});
});

describe('a list re-reading when the files on their way in have landed', () => {
	function watching(reload: () => void): () => void {
		const stop = $effect.root(() => {
			reloadOnLibraryChange(reload);
		});
		flushSync();
		return stop;
	}

	it('asks once when the work ends, and never while files are still arriving', () => {
		const reload = vi.fn();
		const stop = watching(reload);

		imports.busy = 3;
		imports.settled += 1;
		flushSync();
		expect(reload, 'asked while files were still arriving').not.toHaveBeenCalled();

		imports.busy = 0;
		imports.settled += 1;
		flushSync();
		expect(reload).toHaveBeenCalledTimes(1);
		stop();
	});

	it('asks nothing on the first run', () => {
		const reload = vi.fn();
		const stop = watching(reload);
		flushSync();
		expect(reload).not.toHaveBeenCalled();
		stop();
	});
});

describe('a newcomer to a list somebody is reading', () => {
	/** A list drawn in a box that scrolls, scrolled `down` pixels, rows a hundred high. */
	function list(down: number) {
		const box = document.createElement('div');
		box.style.overflowY = 'auto';
		Object.defineProperty(box, 'scrollHeight', { value: 1000 });
		Object.defineProperty(box, 'clientHeight', { value: 100 });
		box.scrollTop = down;
		const wall = document.createElement('div');
		const row = document.createElement('div');
		Object.defineProperty(row, 'offsetHeight', { value: 100 });
		wall.append(row);
		box.append(wall);
		document.body.append(box);
		const held = new HeldNewcomers<{ id: string }>();
		const stop = held.watch(wall);
		held.take([{ id: 'b' }, { id: 'c' }], false);
		return { box, held, stop };
	}

	it('comes straight in while the top of the list is on screen', () => {
		const { box, held, stop } = list(0);
		held.take([{ id: 'a' }, { id: 'b' }, { id: 'c' }], true);
		expect(held.shown.map((row) => row.id)).toEqual(['a', 'b', 'c']);
		expect(held.waiting).toBe(0);
		stop();
		box.remove();
	});

	it('is held with a count while somebody reads further down, and comes in at the top', () => {
		const { box, held, stop } = list(500);
		held.take([{ id: 'a' }, { id: 'b' }, { id: 'c' }], true);
		expect(
			held.shown.map((row) => row.id),
			'the rows being read moved'
		).toEqual(['b', 'c']);
		expect(held.waiting).toBe(1);

		box.scrollTop = 0;
		box.dispatchEvent(new Event('scroll'));
		expect(held.shown.map((row) => row.id)).toEqual(['a', 'b', 'c']);
		expect(held.waiting).toBe(0);
		stop();
		box.remove();
	});

	it('keeps the row a held one pushed off the page drawn, and only that row', () => {
		const { box, held, stop } = list(500);
		// A full page: the newcomer at the head pushes 'd' off its end, and 'b' was deleted.
		held.take([{ id: 'b' }, { id: 'c' }, { id: 'd' }], false);
		held.take([{ id: 'a' }, { id: 'c' }], true);
		expect(
			held.shown.map((row) => row.id),
			'a row left the page under the reader'
		).toEqual(['c', 'd']);
		expect(held.waiting).toBe(1);
		stop();
		box.remove();
	});

	it('draws a new question as it is, wherever the list was scrolled', () => {
		const { box, held, stop } = list(500);
		held.take([{ id: 'x' }, { id: 'y' }], false);
		expect(held.shown.map((row) => row.id)).toEqual(['x', 'y']);
		stop();
		box.remove();
	});
});

describe("a store's own changes", () => {
	it('tell a read begun before one, or during one, that its answer is not to be kept', async () => {
		const changes = new OwnChanges();
		const before = changes.mark();
		let land: () => void = () => undefined;
		const changing = changes.change(() => new Promise<void>((done) => (land = done)));
		const during = changes.mark();
		expect(changes.since(before)).toBe(false);
		land();
		await changing;
		expect(changes.since(during)).toBe(false);
		expect(changes.since(changes.mark())).toBe(true);
	});
});
