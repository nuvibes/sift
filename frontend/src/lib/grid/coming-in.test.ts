/* The arithmetic of files coming into a page: which wait, and which rows stay whole. */
import { describe, expect, it } from 'vitest';
import { lastKept, layPage, movedBy, newcomers, seamFor, withoutNewcomers } from './coming-in';
import type { Layable } from './justify';

const SHAPE = { containerWidth: 400, targetHeight: 120, gutter: 8 };
/* No two rows alike: shapes that repeat fall back into step under a wall laid wrongly. */
const file = (id: string, n = Number(id.replace(/\D/g, ''))): Layable => ({
	id,
	width: 60 + ((n * n * 31 + n * 17) % 113),
	height: 100
});
const files = (letter: string, count: number) =>
	Array.from({ length: count }, (_unused, index) => file(`${letter}${index}`));
const ids = (items: readonly { id: string }[]) => items.map((item) => item.id);
const lay = (items: Layable[], more: Partial<Parameters<typeof layPage>[1]> = {}) =>
	layPage(items, { ...SHAPE, seam: 0, rows: 8, until: null, last: false, ...more });
const held = files('a', 60);

describe('what of an answer waits', () => {
	it('is every file it would put before one already held, never one after them', () => {
		expect(ids(newcomers(files('a', 3), [file('n1'), ...files('a', 5)]))).toEqual(['n1']);
		expect(ids(newcomers(files('a', 3), files('n', 2)))).toEqual(['n0', 'n1']);
	});

	it('is nothing where it only says more of the files held, or follows them', () => {
		expect(withoutNewcomers(held, held.slice(1))).toBeNull();
		expect(withoutNewcomers(held, [...held, file('n1')])).toBeNull();
		expect(withoutNewcomers([], held)).toBeNull();
		expect(withoutNewcomers(held, [])).toBeNull();
	});

	it('is the shape of a file held too, which would lay its row again', () => {
		const [a0, a1] = files('a', 2);
		const said = { ...a1, width: 99, thumb: true };
		expect(withoutNewcomers([a0, a1], [a0, said])).toEqual([a0, { ...a1, thumb: true }]);
	});

	it('leaves the files held in their order, with what the answer says of each', () => {
		const said = { ...file('a1'), thumb: true };
		const [a0, a1, a2, a3, a4] = files('a', 5);
		// a2 is passed over, so it is gone; a4 is past the answer's end, so nothing is said of it.
		const kept = withoutNewcomers([a0, a1, a2, a3, a4], [file('n1'), a0, said, a3]);
		expect(kept).toEqual([a0, said, a3, a4]);
		expect(ids(withoutNewcomers([a0, a1, a2], [a2, a0, a1])!)).toEqual(['a0', 'a1', 'a2']);
	});
});

describe('the rows of a page files come into', () => {
	it.each([1, 2, 3, 9, 25])('stay whole from the one looked at down, with %i above', (count) => {
		const { rows } = lay(held);
		const after = [...files('n', count), ...held];
		const seam = seamFor({ items: held, rows, seam: 0 }, 4, after);
		const now = lay(after, { seam, until: rows[7].tiles.at(-1)!.id });
		expect(now.rows.slice(-4)).toEqual(rows.slice(4));
		expect(now.rows.every((row) => row.filled)).toBe(true);
		expect(ids(now.rows.flatMap((row) => row.tiles))).toEqual(ids(after).slice(0, now.used));
	});

	it('stay whole where files come in between the rows over them too', () => {
		const { rows } = lay(held);
		const after = [...files('n', 3), ...held.slice(0, 4), file('m1'), ...held.slice(4)];
		const seam = seamFor({ items: held, rows, seam: 0 }, 4, after);
		const now = lay(after, { seam, until: rows[7].tiles.at(-1)!.id });
		expect(now.rows.slice(-4)).toEqual(rows.slice(4));
	});

	it('stay whole as a file over them is found to be another shape, or is deleted', () => {
		const { rows } = lay(held);
		for (const after of [held.with(2, { ...held[2], width: 200 }), held.toSpliced(2, 1)]) {
			const seam = seamFor({ items: held, rows, seam: 0 }, 4, after);
			const now = lay(after, { seam, until: rows[7].tiles.at(-1)!.id });
			expect(now.rows.slice(-4)).toEqual(rows.slice(4));
		}
	});

	it('keep the seam they have where it is under the row looked at, or nothing came above', () => {
		const { rows } = lay(held);
		const page = { items: held, rows, seam: 20 };
		expect(seamFor(page, 1, [...files('n', 5), ...held])).toBe(25);
		expect(seamFor({ ...page, seam: 0 }, 4, held)).toBe(0);
		expect(seamFor(page, 1, files('n', 5))).toBe(0);
	});

	it('are laid afresh once files taken off leave the first row short', () => {
		const { rows } = lay(held.slice(1), { seam: 1 });
		expect(rows).toEqual(lay(held.slice(1)).rows);
	});

	it('take the one row left at the end of the list', () => {
		const eight = lay(held).used;
		const nine = lay(held, { rows: 9 }).used;
		expect(lay(held.slice(0, nine), { last: true }).used).toBe(nine);
		expect(lay(held.slice(0, nine)).used).toBe(eight);
	});
});

describe('the last file kept drawn', () => {
	it('is the last of its row, or the nearest before it still there', () => {
		const { rows } = lay(held);
		const last = rows[2].tiles.at(-1)!.id;
		const at = held.findIndex((item) => item.id === last);
		const page = { items: held, rows, seam: 0 };
		expect(lastKept(page, 2, held)).toBe(last);
		expect(lastKept(page, 2, held.toSpliced(at, 1))).toBe(held[at - 1].id);
		expect(lastKept(page, -1, held)).toBeNull();
	});
});

describe('how far what was on screen has moved', () => {
	it('is read off the first file still drawn', () => {
		const were = [
			{ id: 'a', y: 10 },
			{ id: 'b', y: 50 }
		];
		expect(movedBy(were, [{ id: 'b', y: 80 }])).toBe(30);
		expect(movedBy(were, [])).toBe(0);
	});
});
