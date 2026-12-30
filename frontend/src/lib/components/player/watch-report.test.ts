import { afterEach, describe, expect, it, vi } from 'vitest';
import { LEAVING_WAIT_MS, WatchReport, type WatchPiece, type Watched } from './watch-report';

/* A player whose post answers immediately, or, once `hold()` is called, only when `land()` says, so
   a reply can land after the next file began. */
function player() {
	const pieces: WatchPiece[] = [];
	let held = false;
	let release: () => void = () => {};
	const watched: Watched = {
		position: () => 0,
		duration: () => 100,
		rate: () => 1,
		playhead: () => 0,
		viewAt: () => 0,
		post: (piece) => {
			pieces.push(piece);
			if (!held) return Promise.resolve();
			held = false;
			return new Promise<void>((resolve) => {
				release = resolve;
			});
		}
	};
	return {
		watched,
		pieces,
		hold: () => {
			held = true;
		},
		land: () => release()
	};
}

/* Count `ms` of watching on the report, by the clock the tick reads. */
function watch(report: WatchReport, ms: number) {
	const now = vi.spyOn(performance, 'now');
	now.mockReturnValue(1000);
	report.begin();
	now.mockReturnValue(1000 + ms);
	report.accumulate();
	now.mockRestore();
}

describe('a reply that lands after the next file began', () => {
	it('leaves the next sitting with nothing sent and its own heat', async () => {
		const { watched, pieces, hold, land } = player();
		const report = new WatchReport(watched, 10);
		watch(report, 5000);
		hold();
		const closing = report.closePass();
		expect(pieces[0]?.watch_ms).toBe(5000);

		// The next file: a new sitting, counted on its own before the first reply lands.
		report.restart();
		watch(report, 2000);
		land();
		await closing;

		await report.report();
		const next = pieces[1];
		expect(next?.sitting).not.toBe(pieces[0]?.sitting);
		// The whole 2,000 ms, not 2,000 less the last file's 5,000; nothing already reported.
		expect(next?.watch_ms).toBe(2000);
		expect(next?.already_reported_ms).toBeNull();
		expect(next?.heat).toEqual({ '0': 2000 });
	});

	it('still takes what landed off the sitting it was counted for', async () => {
		const { watched, pieces, hold, land } = player();
		const report = new WatchReport(watched, 10);
		watch(report, 5000);
		hold();
		const closing = report.closePass();
		land();
		await closing;
		watch(report, 1000);
		await report.report();
		expect(pieces[1]?.watch_ms).toBe(1000);
		expect(pieces[1]?.already_reported_ms).toBeNull();
	});
});

describe('the last piece of a file left for the next one', () => {
	function held() {
		const sent: { piece: WatchPiece; final: boolean; after?: Promise<void> }[] = [];
		const watched: Watched = {
			...player().watched,
			post: (piece, final, after) => {
				sent.push({ piece, final, after });
				return after ?? Promise.resolve();
			}
		};
		return { watched, sent };
	}

	it('is counted immediately and held until the next first frame', async () => {
		const { watched, sent } = held();
		const report = new WatchReport(watched, 10);
		watch(report, 3000);
		void report.report(true);
		expect(sent[0]?.piece.watch_ms).toBe(3000);
		expect(sent[0]?.final).toBe(true);
		let gone = false;
		void sent[0]?.after?.then(() => (gone = true));
		await Promise.resolve();
		expect(gone).toBe(false);

		report.release();
		await vi.waitFor(() => expect(gone).toBe(true));
	});

	it('goes after a second when no frame comes', async () => {
		vi.useFakeTimers();
		try {
			const { watched, sent } = held();
			const report = new WatchReport(watched, 10);
			void report.report(true);
			let gone = false;
			void sent[0]?.after?.then(() => (gone = true));
			vi.advanceTimersByTime(LEAVING_WAIT_MS - 1);
			await Promise.resolve();
			expect(gone).toBe(false);
			vi.advanceTimersByTime(1);
			await Promise.resolve();
			expect(gone).toBe(true);
		} finally {
			vi.useRealTimers();
		}
	});

	it('is not held on the way out of the page', () => {
		const { watched, sent } = held();
		void new WatchReport(watched, 10).report();
		expect(sent[0]?.after).toBeUndefined();
	});
});

describe('pieces of one sitting that are on their way together', () => {
	/* Each post waits for its own answer; the clock stands still but for what `spend` adds. */
	function slow(viewAt = 0) {
		let now = 1000;
		let at = 4;
		vi.spyOn(performance, 'now').mockImplementation(() => now);
		const pieces: WatchPiece[] = [];
		const answers: { land: () => void; fail: () => void }[] = [];
		const report = new WatchReport(
			{
				...player().watched,
				position: () => at,
				viewAt: () => viewAt,
				post: (piece) => {
					pieces.push(piece);
					return new Promise<void>((land, fail) =>
						answers.push({ land, fail: () => fail(new Error('gone')) })
					);
				}
			},
			10
		);
		/** `ms` of watching; `to` is where a move by hand left the playhead meanwhile. */
		const spend = (ms: number, to = at) => {
			report.begin();
			now += ms;
			at = to;
			report.accumulate();
		};
		const sum = (of: (piece: WatchPiece) => number) =>
			pieces.reduce((all, one) => all + of(one), 0);
		return { report, pieces, answers, spend, sum };
	}
	const settled = () => new Promise((done) => setTimeout(done, 0));
	const heatOf = (piece: WatchPiece) =>
		Object.values(piece.heat ?? {}).reduce((all, one) => all + one, 0);

	afterEach(() => vi.restoreAllMocks());

	it('says each second once when the file is left before the first piece is answered', async () => {
		const { report, pieces, answers, spend, sum } = slow(3000);
		spend(5000);
		report.tick();
		spend(1000);
		void report.report();
		expect(pieces.map((one) => [one.watch_ms, one.already_reported_ms])).toEqual([
			[5000, null],
			[1000, 5000]
		]);
		expect(sum(heatOf)).toBe(6000);
		expect(sum((one) => one.speeds?.['1'] ?? 0)).toBe(6000);
		for (const one of answers) one.land();
		await settled();
	});

	it('says each move and each play through once', async () => {
		const { report, pieces, answers, spend, sum } = slow(3000);
		spend(4000);
		spend(1000, 60);
		report.ended();
		report.tick();
		void report.report();
		expect(sum((one) => one.seeks ?? 0)).toBe(1);
		expect(pieces.flatMap((one) => one.seek_log ?? [])).toHaveLength(1);
		expect(sum((one) => one.completions ?? 0)).toBe(1);
		for (const one of answers) one.land();
		await settled();
	});

	it('sends again what failed, and only that', async () => {
		const { report, pieces, answers, spend } = slow(3000);
		spend(4000);
		spend(1000, 60);
		report.ended();
		report.tick();
		answers[0].fail();
		await settled();
		spend(1000);
		void report.report();
		expect(pieces[1]).toMatchObject({
			watch_ms: 6000,
			already_reported_ms: null,
			heat: { '0': 5000, '6': 1000 },
			speeds: { '1': 6000 },
			seeks: 1,
			completions: 1
		});
		expect(pieces[1].seek_log).toEqual([{ from_ms: 4000, to_ms: 60_000 }]);
	});

	it('keeps in its pass what failed to close it', async () => {
		const { report, pieces, answers, spend } = slow(3000);
		spend(5000);
		report.tick();
		spend(1000);
		const closing = report.closePass();
		answers[1].fail();
		await closing;
		void report.report();
		expect(pieces.map((one) => [one.watch_ms, one.already_reported_ms])).toEqual([
			[5000, null],
			[1000, 5000],
			[1000, 5000]
		]);
	});

	it.each([
		['before', [0, 1]],
		['after', [1, 0]]
	])('keeps the time of a piece that fails %s its pass has closed', async (_when, order) => {
		const { report, pieces, answers, spend } = slow(3000);
		spend(5000);
		report.tick();
		spend(1000);
		void report.closePass();
		for (const at of order) {
			if (at === 0) answers[0].fail();
			else answers[1].land();
			await settled();
		}
		spend(2000);
		void report.report();
		expect(pieces.map((one) => [one.watch_ms, one.already_reported_ms])).toEqual([
			[5000, null],
			[1000, 5000],
			[7000, null]
		]);
	});

	it('starts the next pass with what a later piece already took', async () => {
		const { report, pieces, answers, spend } = slow();
		spend(5000);
		const closing = report.closePass();
		spend(1000);
		const second = report.closePass();
		answers[0].land();
		await closing;
		answers[1].land();
		await second;
		spend(2000);
		void report.report();
		expect(pieces.map((one) => [one.watch_ms, one.already_reported_ms])).toEqual([
			[5000, null],
			[1000, 5000],
			[2000, null]
		]);
	});
});
