/*
 * Every step of every tour, on or off, points at a control that still carries its `data-tip`: a
 * renamed or removed control fails here before a tour points at nothing.
 */
import { describe, expect, it } from 'vitest';

import { TOURS } from './tours';

const SOURCES = import.meta.glob(['/src/lib/**/*.svelte', '/src/routes/**/*.svelte'], {
	query: '?raw',
	import: 'default',
	eager: true
}) as Record<string, string>;

const NAV = import.meta.glob('/src/lib/components/shell/nav.ts', {
	query: '?raw',
	import: 'default',
	eager: true
}) as Record<string, string>;

/** Whether some control in the tree carries this anchor. */
export function anchored(at: string, sources: Record<string, string>, nav: string): boolean {
	const literal = `data-tip="${at}"`;
	if (Object.values(sources).some((text) => text.includes(literal))) return true;
	const rail = /^rail-(.+)$/.exec(at);
	if (!rail) return false;
	const drawn = Object.values(sources).some((text) => text.includes('data-tip="rail-{item.id}"'));
	return drawn && nav.includes(`id: '${rail[1]}'`);
}

describe('the tours', () => {
	const nav = Object.values(NAV)[0] ?? '';

	it.each(TOURS.flatMap((tour) => tour.steps.map((step) => [tour.id, step.at] as const)))(
		'%s points at %s, which a control still carries',
		(_, at) => {
			expect(anchored(at, SOURCES, nav)).toBe(true);
		}
	);

	it('fails for an anchor nothing carries', () => {
		expect(anchored('no-such-control', SOURCES, nav)).toBe(false);
		expect(anchored('rail-no-such-row', SOURCES, nav)).toBe(false);
	});

	it('are four and no more', () => {
		expect(TOURS.map((one) => one.id)).toEqual([
			'tour.first_run',
			'tour.guest',
			'tour.first_swap',
			'tour.theater'
		]);
	});
});
