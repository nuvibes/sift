/** What the first-few gate refuses, driven with lines written for the purpose.
 *
 * `scripts/check_first_few.js` holds every long list to the growing steps of `ShowMore`.
 */

import { describe, expect, it } from 'vitest';

import { SHOW_ALL_NAMED, stepFaultsIn } from '../../../scripts/lib/first-few.js';

const A_SCREEN = 'lib/settings-ui/SupportedSites.svelte';
const faults = (code: string, where = A_SCREEN) =>
	stepFaultsIn(code, where).map((one: { what: string }) => one.what);

describe('the first-few gate', () => {
	it.each([
		['a fold that opens a whole list', '<Fold summary="Show all {counted(n)} Sites">'],
		['a press that opens a whole list', '<Button>Show all</Button>'],
		['the words held in a copy table', 'showAll: (n: number) => `Show all ${n} Sites`']
	])('refuses %s', (_name, code) => {
		expect(faults(code)).toEqual([expect.stringContaining('"Show all"')]);
	});

	it.each([
		['a hand-written step', '<Button>Show {counted(left)} more</Button>'],
		['a step in a copy table', 'more: (n: number) => `Show ${counted(n)} more`'],
		['a hand-written fold back', "<Button>{'Show fewer'}</Button>"]
	])('refuses %s', (_name, code) => {
		expect(faults(code)).toEqual([expect.stringContaining('step words written by hand')]);
	});

	it.each([
		['a step added by hand', 'unfolded += FIRST_FEW;', 'by hand from FIRST_FEW'],
		['a step added to what is held', 'const wanted = files.length + FIRST_FEW;', 'by hand from'],
		['a step with the number first', 'wanted = FIRST_FEW + files.length;', 'by hand from'],
		['a step said by hand', 'reveals: Math.min(FIRST_FEW, left)', 'by hand from']
	])('refuses %s', (_name, code, what) => {
		expect(faults(code)).toEqual([expect.stringContaining(what)]);
		expect(faults(code, 'lib/components/common/first-few.ts')).toEqual([]);
	});

	it.each([
		['a doubled step', 'let shown = $state(FIRST_FEW * 2);'],
		['a step and a bit', 'shown += FIRST_FEW + 1;'],
		['the number defined again', 'const FIRST_FEW = 6;']
	])('refuses %s', (_name, code) => {
		expect(faults(code)).toEqual([expect.stringContaining('a second step size')]);
	});

	it('lets the presses that lead elsewhere or filter say "Show all", each named with why', () => {
		for (const [where, why] of Object.entries(SHOW_ALL_NAMED)) {
			expect(why.length).toBeGreaterThan(10);
			expect(
				faults("{needsYou ? 'Show all groups' : 'Show groups that need your input'}", where)
			).toEqual([]);
		}
	});

	it('lets the shared press write its own words, and passes what is not a step', () => {
		expect(faults('Show {counted(step)} more', 'lib/components/common/ShowMore.svelte')).toEqual(
			[]
		);
		expect(faults('<Button>Show the queue of {counted(n)} runs</Button>')).toEqual([]);
		expect(faults('<Button>Show allowed Sites</Button>')).toEqual([]);
		expect(faults('steps.more(); // FIRST_FEW a press')).toEqual([]);
		expect(faults('const folds = stepping.shown > FIRST_FEW;')).toEqual([]);
	});
});
