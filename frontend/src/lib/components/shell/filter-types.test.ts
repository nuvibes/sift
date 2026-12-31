/*
 * THE ONE LIST OF FILTERS holds: every wall has every filter type, offered as a column or greyed
 * with a reason, and no wall declares a column anywhere but `filter-types.ts`.
 */

import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';
import {
	ADMIN_ONLY,
	BY_SUBJECT,
	FILTER_TYPE_IDS,
	NOT_YET,
	emptyColumnSaid,
	greyedOn,
	lacksSaid,
	means,
	reasonRank,
	declaredWhy,
	typeOf,
	type Subject
} from './filter-types';

const WALLS = Object.keys(BY_SUBJECT) as Subject[];

function offeredTypes(subject: Subject): string[] {
	return BY_SUBJECT[subject].filter((one) => !one.retired).map(typeOf);
}

describe('every wall against every filter type', () => {
	it.each(WALLS)('the %s wall offers each type once or shows it greyed with why', (subject) => {
		const offered = offeredTypes(subject);
		const greyed = greyedOn(subject, { isAdmin: true }).map((one) => one.type);
		expect(new Set(offered).size, 'a type offered twice').toBe(offered.length);
		expect(
			offered.filter((type) => greyed.includes(type)),
			'offered and greyed'
		).toEqual([]);
		expect([...offered, ...greyed].sort()).toEqual([...FILTER_TYPE_IDS].sort());
	});

	it.each(WALLS)('every column on the %s wall is a filter type of the one list', (subject) => {
		expect(offeredTypes(subject).filter((type) => !FILTER_TYPE_IDS.includes(type))).toEqual([]);
	});

	it.each(WALLS)('the %s wall offers every type meant for it, or says it is coming', (subject) => {
		const offered = offeredTypes(subject);
		// A column where the list says the type means nothing is a reason that is not true.
		expect(offered.filter((type) => !means(type, subject))).toEqual([]);
		// A type meant here and dropped from the wall's columns is a filter forgotten.
		const forgotten = FILTER_TYPE_IDS.filter(
			(type) =>
				means(type, subject) && !offered.includes(type) && declaredWhy(subject, type) !== NOT_YET
		);
		expect(forgotten).toEqual([]);
	});

	it('every type is offered somewhere, so a greyed row has words and a mark', () => {
		const somewhere = new Set(WALLS.flatMap(offeredTypes));
		expect(FILTER_TYPE_IDS.filter((type) => !somewhere.has(type))).toEqual([]);
	});

	it.each(WALLS)('each reason on the %s wall is one short clause', (subject) => {
		for (const one of greyedOn(subject, { isAdmin: false, fixed: ['loops'] })) {
			expect(one.why, one.type).toMatch(/^[a-z][\x20-\x7e]{8,60}$/);
			expect(one.why, one.type).not.toMatch(/[.;]$/);
		}
	});

	it('an admin column is greyed for anybody else, and a column every row shares is too', () => {
		const guest = greyedOn('person', { isAdmin: false });
		expect(guest.find((one) => one.type === 'sharing')?.why).toBe(ADMIN_ONLY);
		const loops = greyedOn('asset', { isAdmin: true, fixed: ['loops'] });
		expect(loops.find((one) => one.type === 'loops')?.why).toBe('every file here has a Loop');
	});

	it('greyed rows lead with the reasons that may change, then go by name', () => {
		// Coming, then an admin's, then a column every row shares, then what the wall is not.
		const order = [
			NOT_YET,
			ADMIN_ONLY,
			'every file here has a Loop',
			'describes files, not people'
		];
		const ranks = order.map(reasonRank);
		expect(ranks).toEqual([...ranks].sort((a, b) => a - b));
		expect(new Set(ranks).size).toBe(order.length);
		for (const subject of WALLS) {
			const rows = greyedOn(subject, { isAdmin: false, fixed: ['loops'] });
			const keys = rows.map((one) => [reasonRank(one.why), one.label] as const);
			const sorted = [...keys].sort((a, b) => a[0] - b[0] || a[1].localeCompare(b[1]));
			expect(keys, subject).toEqual(sorted);
		}
		// On a guest's People wall an admin's columns come before what describes only files.
		const guest = greyedOn('person', { isAdmin: false }).map((one) => one.why);
		expect(guest.indexOf(ADMIN_ONLY)).toBeLessThan(
			guest.findIndex((why) => why.startsWith('describes'))
		);
	});

	it('none is still to be built where a reason exists', () => {
		const rows = greyedOn('photo_set', { isAdmin: true });
		expect(rows.find((one) => one.type === 'media')?.why).toBe('describes files, not Photo Sets');
		expect(rows.filter((one) => one.why === NOT_YET).map((one) => one.type)).toEqual([]);
	});

	it.each(WALLS)('the %s wall has no filter type still to be built', (subject) => {
		const rows = greyedOn(subject, { isAdmin: true });
		expect(rows.filter((one) => one.why === NOT_YET).map((one) => one.type)).toEqual([]);
	});
});

const HERE = dirname(fileURLToPath(import.meta.url));
const SOURCE = join(HERE, '..', '..', '..');

function everySource(dir: string): string[] {
	return readdirSync(dir).flatMap((name) => {
		const path = join(dir, name);
		if (statSync(path).isDirectory()) return everySource(path);
		return /\.(ts|svelte)$/.test(name) && !/\.test\./.test(name) ? [path] : [];
	});
}

describe('why a column has nothing in it', () => {
	it.each(WALLS)('every counted column on the %s wall has its own sentence', (subject) => {
		for (const one of BY_SUBJECT[subject].filter((column) => !column.retired && !column.span)) {
			expect(lacksSaid(subject, one), one.key).not.toBeUndefined();
			expect(emptyColumnSaid(subject, one.key), one.key).toMatch(
				/^(?:No [\x20-\x7e]+ here [^.]+|There aren't any [\x20-\x7e]+ to filter)\.$/
			);
		}
	});

	it('says what the cards lack, and that there are none where every card has a value', () => {
		expect(emptyColumnSaid('asset', 'duration')).toBe('No file here has a duration.');
		expect(emptyColumnSaid('asset', 'left_out')).toBe('No file here has failed.');
		expect(emptyColumnSaid('asset', 'rating')).toBe("There aren't any files to filter.");
		expect(emptyColumnSaid('asset', 'gender')).toBe(
			'No file here has a person with a known gender.'
		);
		expect(emptyColumnSaid('person', 'gender')).toBe('No Person here has a known gender.');
		expect(emptyColumnSaid('person', 'sharing')).toBe(
			'No Person here is shared or restricted directly.'
		);
		expect(emptyColumnSaid('asset', 'never-a-column')).toBe("There's nothing to filter by here.");
	});
});

describe('the list is the only place a wall declares its filters', () => {
	it('no other module declares a column or a list of them', () => {
		// A column written out, or a list of them; a list derived from this one is not a declaration.
		const declaring =
			/:\s*(?:readonly\s+)?Facet(?:\[\])?\s*=\s*[[{]|\bkey: '[a-z_]+', label: '[^']+', icon: /;
		const elsewhere = everySource(SOURCE)
			.filter((path) => !path.endsWith(join('shell', 'filter-types.ts')))
			.filter((path) => declaring.test(readFileSync(path, 'utf8')))
			.map((path) => relative(SOURCE, path));
		expect(elsewhere).toEqual([]);
	});
});
