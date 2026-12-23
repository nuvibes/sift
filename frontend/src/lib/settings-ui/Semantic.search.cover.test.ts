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
