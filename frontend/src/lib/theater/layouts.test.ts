import { describe, expect, it } from 'vitest';

import {
	grown,
	layout,
	LAYOUTS,
	MOST_CELLS,
	named,
	readShape,
	remove,
	template,
	pictureOf,
	area,
	type Shape
} from './layouts';

function picture(shape: Shape): string[] {
	const rows: string[] = [];
	for (let row = 0; row < shape.rows; row += 1) {
		let line = '';
		for (let col = 0; col < shape.cols; col += 1) {
			const at = shape.slots.findIndex(
				(slot) =>
					row >= slot.row &&
					row < slot.row + slot.rowSpan &&
					col >= slot.col &&
					col < slot.col + slot.colSpan
			);
			line += at === -1 ? '.' : String(at + 1);
		}
		rows.push(line);
	}
	return rows;
}

const ONE: Shape = { rows: 1, cols: 1, slots: [{ row: 0, col: 0, rowSpan: 1, colSpan: 1 }] };

const WIDE_OVER_TWO: Shape = {
	rows: 2,
	cols: 2,
	slots: [
		{ row: 0, col: 0, rowSpan: 1, colSpan: 2 },
		{ row: 1, col: 0, rowSpan: 1, colSpan: 1 },
		{ row: 1, col: 1, rowSpan: 1, colSpan: 1 }
	]
};

describe('the Layouts chooser', () => {
	it('names every layout Grid, 1x3 before 1x2 (L)', () => {
		expect(LAYOUTS.map((one) => one.label)).toEqual([
			'Grid 1x1',
			'Grid 1x2 (P)',
			'Grid 1x3',
			'Grid 1x2 (L)',
			'Grid 2x2'
		]);
	});
});

describe('the most cells a wall holds', () => {
	it('is the largest layout, and every layout holds only the places of its grid', () => {
		const largest = Math.max(...LAYOUTS.map((one) => one.shape.slots.length));
		expect(MOST_CELLS).toBe(largest);
		for (const one of LAYOUTS) {
			expect(Object.keys(one).sort(), `${one.id} carries something beside its grid`).toEqual(
				one.tooltip === undefined ? ['id', 'label', 'shape'] : ['id', 'label', 'shape', 'tooltip']
			);
		}
	});

	it('stays under the six connections a browser opens to one server', () => {
		expect(MOST_CELLS).toBeLessThan(6);
	});
});

describe('adding a feed', () => {
	it('takes a wall of one to the shape of two', () => {
		expect(picture(grown(ONE) ?? ONE)).toEqual(['12']);
	});

	it('walks every rung, and each one is a shape the picker offers', () => {
		let shape: Shape | null = ONE;
		const walked: string[][] = [];
		while (shape !== null) {
			walked.push(picture(shape));
			expect(named(shape), 'every rung is a preset').not.toBeNull();
			shape = grown(shape);
		}

		expect(walked).toEqual([['1'], ['12'], ['123'], ['12', '34']]);
	});

	it('stops at the top rather than growing a fifth place', () => {
		const top = layout('grid').shape;
		expect(grown(top), 'the grid is the largest wall').toBeNull();
	});

	it('hands out a copy, never the preset itself', () => {
		const first = grown(ONE);
		if (first) {
			first.slots[0].col = 9;
			first.slots.pop();
		}

		expect(grown(ONE)?.slots, 'the ladder handed out the preset itself').toHaveLength(2);
		expect(layout('side_by_side').shape.slots[0].col, 'and a slot inside it').toBe(0);
	});

	it('straightens a shape that is not on the ladder, from how many cells it has', () => {
		const stacked: Shape = {
			rows: 2,
			cols: 1,
			slots: [
				{ row: 0, col: 0, rowSpan: 1, colSpan: 1 },
				{ row: 1, col: 0, rowSpan: 1, colSpan: 1 }
			]
		};

		expect(picture(grown(stacked) ?? stacked)).toEqual(['123']);
	});
});

describe('removing a feed', () => {
	it('keeps the last one', () => {
		expect(remove(ONE, 0).slots.length).toBe(1);
	});

	it('takes a two-by-two down to three side by side, whichever cell goes', () => {
		for (const index of [0, 1, 2, 3]) {
			const shape = remove(layout('grid').shape, index);
			expect(named(shape), `removing cell ${index + 1} left two over one`).toBe(
				'side_by_side_by_side'
			);
			expect(picture(shape)).toEqual(['123']);
		}
	});

	it('walks every rung back down to one', () => {
		let shape = layout('grid').shape;
		const seen: (string | null)[] = [];
		while (shape.slots.length > 1) {
			shape = remove(shape, 0);
			seen.push(named(shape));
		}
		expect(seen).toEqual(['side_by_side_by_side', 'side_by_side', 'single']);
	});

	it('straightens a saved custom shape the ladder has a rung for', () => {
		const stacked: Shape = {
			rows: 3,
			cols: 1,
			slots: [
				{ row: 0, col: 0, rowSpan: 1, colSpan: 1 },
				{ row: 1, col: 0, rowSpan: 1, colSpan: 1 },
				{ row: 2, col: 0, rowSpan: 1, colSpan: 1 }
			]
		};
		expect(named(remove(stacked, 1))).toBe('side_by_side');
	});

	it('hands out a copy of the rung, never the preset itself', () => {
		const shape = remove(layout('grid').shape, 0);
		shape.slots[0].colSpan = 9;
		expect(layout('side_by_side_by_side').shape.slots[0].colSpan).toBe(1);
	});
});

describe('what is stored', () => {
	it('reads back a shape it wrote', () => {
		expect(readShape(JSON.parse(JSON.stringify(WIDE_OVER_TWO)))).toEqual(WIDE_OVER_TWO);
	});

	it("reads the server's own spelling of a span", () => {
		const read = readShape({
			rows: 1,
			cols: 2,
			slots: [{ row: 0, col: 0, row_span: 1, col_span: 2 }]
		});
		expect(read?.slots[0].colSpan).toBe(2);
	});

	it('refuses a shape whose cells overlap', () => {
		expect(
			readShape({
				rows: 1,
				cols: 2,
				slots: [
					{ row: 0, col: 0, rowSpan: 1, colSpan: 2 },
					{ row: 0, col: 1, rowSpan: 1, colSpan: 1 }
				]
			}),
			'two cells over one square would draw one on top of the other'
		).toBeNull();
	});

	it('refuses a cell that reaches past the edge', () => {
		expect(
			readShape({ rows: 1, cols: 1, slots: [{ row: 0, col: 0, rowSpan: 1, colSpan: 2 }] })
		).toBeNull();
	});

	it('refuses more cells than a wall may hold', () => {
		const slots = Array.from({ length: MOST_CELLS + 1 }, (_, at) => ({
			row: 0,
			col: at,
			rowSpan: 1,
			colSpan: 1
		}));
		expect(readShape({ rows: 1, cols: MOST_CELLS + 1, slots })).toBeNull();
	});

	it('names a shape that is one of the presets, and nothing else', () => {
		expect(named(layout('grid').shape)).toBe('grid');
		expect(named(WIDE_OVER_TWO)).toBeNull();
	});

	it('files a stacked pair as the landscape pair, so a wall saved stacked opens stacked', () => {
		expect(picture(layout('stacked').shape)).toEqual(['1', '2']);
		expect(named(layout('stacked').shape)).toBe('stacked');
		expect([layout('side_by_side').tooltip, layout('stacked').tooltip]).toEqual([
			'Portrait',
			'Landscape'
		]);
	});
});

describe('what CSS is handed', () => {
	it('names as many tracks as the shape has', () => {
		expect(template({ rows: 2, cols: 3, slots: [] })).toBe(
			'repeat(2, var(--feed-height, 1fr)) / repeat(3, minmax(0, auto))'
		);
	});

	it('sizes the rows from the feed height, falling back to a share of the wall', () => {
		const rows = template({ rows: 2, cols: 2, slots: [] }).split(' / ')[0];
		expect(rows).toContain('var(--feed-height');
		expect(rows, 'an unmeasured wall still lays out').toContain('1fr');
	});

	it('counts tracks from one, because CSS does', () => {
		expect(area({ row: 0, col: 0, rowSpan: 1, colSpan: 2 })).toBe('1 / 1 / span 1 / span 2');
	});
});

describe('a PICTURE of a shape, which is not the shape itself', () => {
	it('gives every place the same square, in both directions', () => {
		expect(pictureOf({ rows: 2, cols: 3, slots: [] }, '10px')).toBe(
			'repeat(2, 10px) / repeat(3, 10px)'
		);
	});

	it('never hands a diagram a track sized by its contents', () => {
		const drawn = pictureOf({ rows: 2, cols: 2, slots: [] }, '12px');
		expect(drawn).not.toContain('auto');
		expect(drawn).not.toContain('fr');
		expect(drawn).not.toContain('--feed-height');
	});

	it("is a different answer from the wall's own template for the same shape", () => {
		const shape: Shape = { rows: 2, cols: 2, slots: [] };
		expect(pictureOf(shape, '10px')).not.toBe(template(shape));
	});

	it('says where the places are, at whatever size it is given', () => {
		const small = pictureOf({ rows: 3, cols: 1, slots: [] }, '6px');
		const large = pictureOf({ rows: 3, cols: 1, slots: [] }, '24px');
		expect(small.replace(/6px/g, 'SIDE')).toBe(large.replace(/24px/g, 'SIDE'));
	});
});
