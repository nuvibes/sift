import { describe, expect, it } from 'vitest';

import { compareCoverage, describeMove, measure } from '../../../scripts/lib/coverage-ratchet.js';

const RECORDED = { untouched: 0, lines: 80, uncovered_lines: 200 };

const share = (covered: number, total: number) => Math.round((covered / total) * 10000) / 100;

describe('a coverage move', () => {
	it('is not a regression when a well-covered file is deleted', () => {
		const verdict = compareCoverage(RECORDED, {
			untouched: 0,
			lines: share(700, 900),
			uncovered_lines: 200
		});
		expect(verdict.regressed).toEqual([]);
		expect(verdict.worse).toEqual([]);
	});

	it('is not a regression when code arrives covered better than the average', () => {
		const verdict = compareCoverage(RECORDED, {
			untouched: 0,
			lines: share(895, 1100),
			uncovered_lines: 205
		});
		expect(verdict.regressed).toEqual([]);
		expect(verdict.worse).toEqual(['uncovered_lines']);
		expect(verdict.better).toEqual([]);
	});

	it('is a regression when code arrives with thin coverage', () => {
		const verdict = compareCoverage(RECORDED, {
			untouched: 0,
			lines: share(820, 1100),
			uncovered_lines: 280
		});
		expect(verdict.regressed).toEqual(['lines']);
		expect(verdict.worse).toEqual([]);
	});

	it('is not a regression when a poorly covered file is deleted', () => {
		const verdict = compareCoverage(RECORDED, {
			untouched: 0,
			lines: share(790, 900),
			uncovered_lines: 110
		});
		expect(verdict.regressed).toEqual([]);
		expect(verdict.better).toEqual(['uncovered_lines']);
	});

	it('still refuses a file no test reaches, whatever the lines do', () => {
		const verdict = compareCoverage(RECORDED, { untouched: 1, lines: 90, uncovered_lines: 100 });
		expect(verdict.regressed).toEqual(['untouched']);
	});

	it('names nothing when every number is where it was recorded', () => {
		expect(compareCoverage(RECORDED, { ...RECORDED })).toEqual({
			regressed: [],
			worse: [],
			better: []
		});
	});

	it('says why a move with one number worse is not a regression', () => {
		const measured = { untouched: 0, lines: 80.2, uncovered_lines: 201 };
		const said = describeMove(RECORDED, measured, compareCoverage(RECORDED, measured));
		expect(said).toContain('worse:  uncovered_lines 201 (recorded 200)');
		expect(said).toContain('Not a regression');
	});
});

describe('the numbers read from a coverage report', () => {
	it('counts the uncovered lines from the totals and the untouched files by name', () => {
		const summary = {
			total: { lines: { pct: 75, total: 8, covered: 6 } },
			'a.ts': { lines: { pct: 100, total: 4, covered: 4 } },
			'b.ts': { lines: { pct: 50, total: 4, covered: 2 } },
			'c.ts': { lines: { pct: 0, total: 0, covered: 0 } }
		};
		expect(measure(summary)).toEqual({ untouched: 1, lines: 75, uncovered_lines: 2 });
	});
});
