/** What the design fence counts as a literal size, and what naming one as drawn to size does. */

import { describe, expect, it } from 'vitest';

import {
	DRAWN_TO_SIZE,
	lengthsIn,
	metNothing,
	notNamed,
	sizesIn
} from '../../../scripts/lib/drawn-to-size.js';

const HERE = 'lib/components/Grip.svelte';
const GRIP = [
	{
		where: HERE,
		selector: '.grip',
		sizes: ['inline-size: 22px', 'block-size: 22px'],
		why: 'the hold on a corner'
	}
];
const SHEET = '.grip {\n\tinline-size: 22px;\n\tblock-size: 22px;\n}\n';
const left = (sheet: string, where = HERE, met = new Set<string>()) =>
	notNamed(where, sizesIn(sheet), met, GRIP).map((one) => `${one.selector} ${one.declaration}`);

describe('what is a literal', () => {
	it('is read with the rule and the whole declaration it stands in', () => {
		expect(
			sizesIn('.a,\n.b {\n\tcolor: red;\n\t--wide: min(\n\t\t9px,\n\t\t94vw\n\t);\n}')
		).toEqual([]);
		expect(sizesIn('.a,\n.b {\n\tcolor: red;\n\t--a-width: min(9px, 94vw);\n}')).toEqual([
			{ selector: '.a, .b', declaration: '--a-width: min(9px, 94vw)' }
		]);
		expect(lengthsIn('@media (max-width: 9px) {\n\t.a {\n\t\tgap: 3px;\n\t}\n}')).toEqual([
			{ selector: '.a', declaration: 'gap: 3px' }
		]);
	});

	it.each([
		['a breakpoint', '@media (max-width: 767px) {\n\t.a {\n\t\twidth: 100%;\n\t}\n}'],
		['the pixel a round() steps by', '.a {\n\theight: round(up, 1.5lh, 1px);\n}'],
		['a token', '.a {\n\theight: var(--control-height);\n}']
	])('is not %s', (_name, sheet) => {
		expect(sizesIn(sheet)).toEqual([]);
	});
});

describe('a size named as drawn to size', () => {
	it('is not counted', () => {
		expect(left(SHEET)).toEqual([]);
	});

	it('is counted in another file, under another selector, and at another number', () => {
		expect(left(SHEET, 'lib/components/Other.svelte')).toHaveLength(2);
		expect(left(SHEET.replace('.grip', '.grab'))).toHaveLength(2);
		expect(left(SHEET.replace('inline-size: 22px', 'inline-size: 23px'))).toEqual([
			'.grip inline-size: 23px'
		]);
	});

	it('covers one declaration, so a second of the same is counted', () => {
		expect(left(SHEET + SHEET)).toEqual(['.grip inline-size: 22px', '.grip block-size: 22px']);
	});

	it('is reported once nothing answers to it', () => {
		const met = new Set<string>();
		left(SHEET.replace('block-size: 22px', 'block-size: var(--chip-height-sm)'), HERE, met);
		expect(metNothing(met, GRIP)).toEqual([`${HERE} | .grip | block-size: 22px`]);
		left(SHEET, HERE, met);
		expect(metNothing(met, GRIP)).toEqual([]);
	});
});

it('names each thing once, with a reason of its own', () => {
	const names = DRAWN_TO_SIZE.flatMap((one) =>
		one.sizes.map((size) => `${one.where} | ${one.selector} | ${size}`)
	);
	expect(new Set(names).size).toBe(names.length);
	const reasons = DRAWN_TO_SIZE.map((one) => one.why);
	expect(new Set(reasons).size).toBe(reasons.length);
	expect(reasons.filter((why) => why.trim().length < 20)).toEqual([]);
});
