/* Time watched is charged to the part of the file it was watched in. */
import { afterEach, expect, it, vi } from 'vitest';
import { WatchReport, type WatchPiece } from './watch-report';

afterEach(() => vi.restoreAllMocks());

/** The map sent for one stretch of `ms`, over a file of 100 seconds in ten parts. */
async function watched(from: number, to: number, ms: number) {
	const pieces: WatchPiece[] = [];
	let position = from;
	const report = new WatchReport(
		{
			position: () => position,
			duration: () => 100,
			rate: () => 1,
			playhead: () => position,
			viewAt: () => 0,
			post: async (piece) => void pieces.push(piece)
		},
		10
	);
	const now = vi.spyOn(performance, 'now').mockReturnValue(1000);
	report.begin();
	position = to;
	now.mockReturnValue(1000 + ms);
	await report.report();
	return pieces[0];
}

it('goes whole to the one part it was played inside', async () => {
	const piece = await watched(42, 46, 4000);

	expect(piece.heat).toEqual({ '4': 4000 });
	expect([piece.watch_ms, piece.position_ms, piece.seeks]).toEqual([4000, 46_000, 0]);
});

it('is shared between the parts it ran across, by how long it was in each', async () => {
	expect((await watched(48, 56, 8000)).heat).toEqual({ '4': 2000, '5': 6000 });
});

it('goes to where it started when the playhead was moved, which counts as a move', async () => {
	const piece = await watched(12, 95, 1000);

	expect(piece.heat).toEqual({ '1': 1000 });
	expect(piece.seeks).toBe(1);
});
