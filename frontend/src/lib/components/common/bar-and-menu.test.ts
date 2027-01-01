import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { describe, expect, it } from 'vitest';

import { entityVerbs } from '$lib/components/entity/verbs';
import { faceVerbs, pileVerbs } from '$lib/components/faces/verbs';
import { fileVerbs, type FileVerbHandlers } from '$lib/grid/verbs';
import {
	barShape,
	flatVerbs,
	menuVerbs,
	type Verb,
	type VerbPick
} from '$lib/components/common/verbs';

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

function barIds(verbs: readonly Verb[]): string[] {
	const shape = barShape(verbs);
	const door = shape.door ? [shape.door] : [];
	const named = shape.named.flatMap((verb) => [verb, ...(verb.ways ?? [])]);
	return flatVerbs([...named, ...door, ...shape.rest]).map((verb) => verb.id);
}

function menuIds(verbs: readonly Verb[]): string[] {
	return flatVerbs(menuVerbs(verbs)).map((verb) => verb.id);
}

function onlyInTheMenu(verbs: readonly Verb[]): string[] {
	const bar = new Set(barIds(verbs));
	return menuIds(verbs).filter((id) => !bar.has(id));
}

function meaninglessOverASet(verbs: readonly Verb[]): string[] {
	return flatVerbs(verbs)
		.filter((verb) => verb.singleOnly)
		.map((verb) => verb.id);
}

const noop = () => {};

const PICK: VerbPick = {
	kind: 'tag',
	plural: 'tags',
	ask: async () => ({ choices: [], more: 0 }),
	pick: async () => 'landed'
};

function handlersForFiles(): FileVerbHandlers {
	return {
		tag: PICK,
		rename: noop,
		collect: PICK,
		assign: PICK,
		site: PICK,
		photoSet: PICK,
		song: PICK,
		favorite: noop,
		pin: noop,
		rate: noop,
		move: noop,
		compress: noop,
		edit: noop,
		gif: noop,
		share: noop,
		hide: noop,
		save: noop,
		link: noop,
		autoEnrich: noop,
		enrich: noop,
		play: noop,
		theater: noop,
		remove: noop
	};
}

const saving = { label: () => 'Save', icon: () => 'download' as const };

const PAGES: { page: string; verbs: Verb[] }[] = [
	{
		page: 'a wall of files, over a selection',
		verbs: fileVerbs(
			{
				isAdmin: true,
				canSave: true,
				showingHidden: false,
				count: 12,
				canMove: true,
				canCompress: true,
				handlers: handlersForFiles()
			},
			saving
		)
	},
	{
		page: 'a wall of files, as a guest',
		verbs: fileVerbs(
			{
				isAdmin: false,
				canSave: true,
				showingHidden: false,
				count: 12,
				handlers: handlersForFiles()
			},
			saving
		)
	},
	{
		page: 'a wall of people, tags, collections, Sites or Photo Sets',
		verbs: entityVerbs({
			isAdmin: true,
			handlers: {
				rename: noop,
				tag: PICK,
				favorite: noop,
				pin: noop,
				rate: noop,
				share: noop,
				enrich: noop,
				lookUp: noop,
				hide: noop,
				merge: noop,
				remove: noop
			}
		})
	},
	{
		page: 'a wall of faces',
		verbs: faceVerbs({
			showGroup: noop,
			name: noop,
			agree: noop,
			undo: noop,
			move: noop,
			setAside: noop,
			restore: noop,
			remove: noop
		})
	},
	{
		page: 'a wall of face groups',
		verbs: pileVerbs({ name: noop, setAside: noop, restore: noop, remove: noop })
	}
];

describe('the bar and the menu offer the same verbs', () => {
	for (const { page, verbs } of PAGES) {
		it(`offers the same ids on ${page}`, () => {
			expect(onlyInTheMenu(verbs)).toEqual(meaninglessOverASet(verbs));
		});

		it(`offers the bar nothing the menu has not got, on ${page}`, () => {
			const menu = new Set(menuIds(verbs));
			expect(barIds(verbs).filter((id) => !menu.has(id))).toEqual([]);
		});

		it(`draws every bar verb exactly once on ${page}`, () => {
			const ids = barIds(verbs);
			expect([...new Set(ids)]).toEqual(ids);
		});
	}
});

describe('the bar over a selection of files', () => {
	it('names Play and Delete, joins Add to to the dots, and puts the rest behind them', () => {
		const shape = barShape(PAGES[0].verbs, Number.POSITIVE_INFINITY, true);
		expect(shape.door?.label).toBe('Add to');
		const named = shape.named.map((verb) => verb.id);
		expect(named).toContain('delete');
		const behind = shape.rest.map((verb) => verb.id);
		for (const id of behind) expect(named).not.toContain(id);
		for (const id of ['rate', 'auto-enrich', 'enrich']) expect(behind).toContain(id);
	});
});

describe('the other way to play', () => {
	const files = PAGES[0].verbs;

	it('stands behind the arrow beside Play on the bar, by the name the menu gives it, not behind the dots', () => {
		const shape = barShape(files, Number.POSITIVE_INFINITY, true);
		const play = shape.named.find((verb) => verb.id === 'play');
		expect(play?.ways?.map((verb) => verb.label)).toEqual(['Open in Theater']);
		expect(shape.rest.map((verb) => verb.id)).not.toContain('theater');
	});

	it('is a row of its own in the menu, right below Play whatever the alphabet says', () => {
		const labels = menuVerbs(files).map((verb) => verb.label);
		expect(labels.slice(0, 2)).toEqual(['Play', 'Open in Theater']);
	});

	it('goes behind the dots where there is no Play, or no arrow, to stand beside', () => {
		const alone = files.filter((verb) => verb.id !== 'play');
		expect(barShape(alone, 4, true).rest.map((verb) => verb.id)).toContain('theater');
		const columns = barShape(files, 4, false);
		expect(columns.rest.map((verb) => verb.id)).toContain('theater');
		expect(columns.named.find((verb) => verb.id === 'play')?.ways).toBeUndefined();
	});
});

describe('barShape, asked about cases the application does not have yet', () => {
	const stub = (id: string, extra: Partial<Verb> = {}): Verb => ({
		id,
		label: id,
		icon: 'add',
		run: () => {},
		...extra
	});

	it('keeps a verb that means nothing over a set out of a GROUP as well', () => {
		const shape = barShape([
			stub('put', { children: [stub('one', { singleOnly: true }), stub('many')] })
		]);
		const group = shape.rest.find((verb) => verb.id === 'put');
		expect(group?.children?.map((child) => child.id)).toEqual(['many']);
	});

	it('draws no door at all where every row behind it was such a verb', () => {
		expect(barShape([stub('put', { children: [stub('one', { singleOnly: true })] })])).toEqual({
			named: [],
			rest: [],
			door: null
		});
	});

	it('names the wanted and the destructive one; a group and the stars go behind the dots', () => {
		const shape = barShape(
			[
				stub('put', { children: [stub('one')] }),
				stub('plain'),
				stub('rate', { stars: true }),
				stub('wanted', { primary: true }),
				stub('remove', { destructive: true })
			],
			Number.POSITIVE_INFINITY,
			true
		);
		expect(shape.named.map((verb) => verb.id)).toEqual(['wanted', 'remove']);
		expect(shape.rest.map((verb) => verb.id)).toEqual(['put', 'plain', 'rate']);
		expect(shape.door).toBeNull();
	});

	it('joins the door to the dots on a wide window, and names it as a column on a phone', () => {
		const verbs = [
			stub('add', { primary: true, leads: true, children: [stub('one')] }),
			stub('play', { primary: true }),
			stub('plain')
		];
		const wide = barShape(verbs, Number.POSITIVE_INFINITY, true);
		expect(wide.door?.id).toBe('add');
		expect(wide.named.map((verb) => verb.id)).toEqual(['play']);
		const phone = barShape(verbs, 4, false);
		expect(phone.door).toBeNull();
		expect(phone.named.map((verb) => verb.id)).toEqual(['add', 'play']);
	});
});

const BAR = /<ActionBar\b/;
const NOT_FROM_A_LIST: Record<string, string> = {
	'lib/components/organize/IdentifiedPanel.svelte':
		'one verb, agreeing to the names proposed for the people picked, and there is no right-click menu on that list for it to drift from: a declared list of one would be a claim to two surfaces that does not exist',
	'lib/components/organize/SkippedPanel.svelte':
		'one verb, Try again over the removed files picked, and no right-click menu on that list for it to drift from; the only other door is the same press on one row'
};

const NO_DOOR: Record<string, string> = {
	'lib/components/organize/IdentifiedForPerson.svelte':
		'its verbs are about faces and names, and none of them puts files anywhere',
	'routes/downloads/+page.svelte':
		'its verbs act on downloads, and none of them puts files anywhere'
};

function everySvelteFile(from: string): string[] {
	const found: string[] = [];
	for (const entry of readdirSync(from)) {
		const path = join(from, entry);
		if (statSync(path).isDirectory()) {
			if (relative(SOURCE, path).replaceAll('\\', '/') === 'routes/design') continue;
			found.push(...everySvelteFile(path));
		} else if (entry.endsWith('.svelte')) {
			found.push(path);
		}
	}
	return found;
}

describe('every screen that raises a bar feeds it from the shared split', () => {
	const bars = everySvelteFile(SOURCE)
		.map((path) => ({
			at: relative(SOURCE, path).replaceAll('\\', '/'),
			text: readFileSync(path, 'utf8')
		}))
		.filter((file) => BAR.test(file.text));

	it('finds the bars', () => {
		expect(bars.length).toBeGreaterThan(5);
	});

	for (const { at, text } of bars) {
		const excuse = NOT_FROM_A_LIST[at];
		it(`draws its verbs through barShape: ${at}`, () => {
			const buttons = [...text.matchAll(/<VerbButtons[^>]*verbs=\{([^}]*)\}/g)].map(
				(found) => found[1]
			);
			if (excuse !== undefined) {
				expect(buttons, excuse).toEqual([]);
				return;
			}
			expect(buttons).toHaveLength(1);
			expect(buttons[0]).toMatch(/\bbarShape\(|\bshape\.named\b/);
		});

		it(`keeps the rest of the verbs reachable: ${at}`, () => {
			const door = [...text.matchAll(/<VerbMore[^>]*verbs=\{([^}]*)\}/g)].map((found) => found[1]);
			if (excuse !== undefined) {
				expect(door, excuse).toEqual([]);
				return;
			}
			expect(door).toHaveLength(1);
			expect(door[0]).toMatch(/\bbarShape\(|\bshape\.rest\b/);
		});

		it(`hands the dots the door the split took out: ${at}`, () => {
			if (excuse !== undefined || at in NO_DOOR) return;
			expect(text).toMatch(/<VerbMore[^>]*door=\{shape\.door\}/);
		});
	}
});

const SHARED_VERBS = 'lib/components/common/verbs.ts';
const FILE_HOST = 'lib/components/common/FileVerbs.svelte';
const MENU_DOORS = ['lib/components/AssetView.svelte', 'lib/components/theater/CellMenu.svelte'];

function everySource(from: string): string[] {
	const found: string[] = [];
	for (const entry of readdirSync(from)) {
		const path = join(from, entry);
		if (statSync(path).isDirectory()) {
			if (relative(SOURCE, path).replaceAll('\\', '/') !== 'routes/design') {
				found.push(...everySource(path));
			}
		} else if (/\.(svelte|ts)$/.test(entry) && !/\.test\.(ts|svelte)$/.test(entry)) {
			found.push(path);
		}
	}
	return found;
}

describe('one Add to menu, and no second one', () => {
	const sources = everySource(SOURCE).map((path) => ({
		at: relative(SOURCE, path).replaceAll('\\', '/'),
		text: readFileSync(path, 'utf8')
	}));
	const read = (at: string): string => sources.find((one) => one.at === at)?.text ?? '';

	it('finds the sources it reads', () => {
		for (const at of [SHARED_VERBS, FILE_HOST, ...MENU_DOORS]) expect(read(at), at).not.toBe('');
	});

	it('declares the door once, in the shared builder', () => {
		const declared = sources
			.filter(({ text }) => /\blabel:\s*['"`]Add to['"`]/.test(text))
			.map(({ at }) => at);
		expect(declared).toEqual([SHARED_VERBS]);
	});

	it('draws no Add to row by hand anywhere', () => {
		const byHand = sources
			.filter(({ text }) => /<(ContextMenuItem|PickMenu)\b[^>]*\blabel="Add to"/.test(text))
			.map(({ at }) => at);
		expect(byHand).toEqual([]);
	});

	it('keeps no sheet for a place beside the lists in the file host', () => {
		expect(read(FILE_HOST)).not.toMatch(/<PickDialog\b/);
	});

	it('hands the bar the same list the menu reads', () => {
		const host = read(FILE_HOST);
		expect(host).toMatch(
			/\bbar: \(ids: string\[\][^)]*\) => \(whole \? builtOver\(whole\) : built\(ids\)\),/
		);
		expect(host).toMatch(
			/\bmenu: \(ids: string\[\], subjectId\?: string[^)]*\) =>\s*menuVerbs\(whole \? builtOver\(whole\) : built\(/
		);
	});

	for (const at of MENU_DOORS) {
		it(`draws its Add to off the declared door: ${at}`, () => {
			const text = read(at);
			expect(text).toMatch(/verbs\.menu\(/);
			expect(text).toMatch(/\.find\(\(one\) => one\.id === 'add'\)/);
			expect(text).toMatch(/<VerbMenuItems\b/);
		});
	}
});
