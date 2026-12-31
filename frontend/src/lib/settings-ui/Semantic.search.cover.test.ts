import { expect, it } from 'vitest';

import { switchProgress } from './Semantic.search';

type Switch = Parameters<typeof switchProgress>[0];

const going = (waiting: number | null): Switch =>
	({ described: 30, waiting, on_hold: false, seconds_low: null, seconds_high: null }) as Switch;

it('says it is still counting, with no share done, until the files left are known', () => {
	expect(switchProgress(going(null))).toEqual({
		fraction: null,
		line: 'Calculating: counting the files in your library.'
	});
	expect(switchProgress(going(90))).toEqual({ fraction: 0.25, line: '30 of 120 \u00b7 25%' });
});

type Record = NonNullable<Parameters<typeof switchProgress>[1]>;

const record = (ends: Partial<Record['ends']> | null, done = 60): Record =>
	({ done, total: 240, ends }) as Record;

it("says the task's own count and time, whatever figures came with the switch", () => {
	const ends = { quick: 1200, slow: 1800, unknown: null };
	const { fraction, line } = switchProgress(going(90), record(ends));
	expect(fraction).toBe(0.25);
	expect(line).toMatch(/^60 of 240 \u00b7 25% \u00b7 About .* left$/);
	expect(switchProgress(going(null), record(ends)).line).toBe(line);

	expect(switchProgress(going(90), record(ends), true).line).toContain('slower in eco mode');
	expect(switchProgress(going(90), record(null)).line).toBe('60 of 240 \u00b7 25%');
	expect(switchProgress(going(90), record(ends, 240)).line).toBe('240 of 240 \u00b7 100%');
	const held = { ...going(90), on_hold: true };
	expect(switchProgress(held, record(ends)).line).toBe('60 of 240 \u00b7 25%');
});

it('draws no progress for a library with nothing to describe', () => {
	const nothing = { ...going(0), described: 0 };
	expect(switchProgress(nothing)).toEqual({ fraction: null, line: '' });
});

it('never says the count of a run that ended before the switch was pressed', () => {
	const ended = { ...record(null, 240), state: 'idle' } as Record;
	const pressed = { ...going(240), described: 0 };
	expect(switchProgress(pressed, ended)).toEqual({ fraction: 0, line: '0 of 240 \u00b7 0%' });
	// With nothing waiting it is this switch that ended.
	expect(switchProgress({ ...going(0), described: 240 }, ended).fraction).toBe(1);
});
