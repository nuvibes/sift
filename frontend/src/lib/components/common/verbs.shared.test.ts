import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { fileVerbs, withoutVerbs, type FileVerbHandlers } from '$lib/grid/verbs';
import { entityVerbs, type EntityVerbHandlers } from '$lib/components/entity/verbs';
import { flatVerbs, menuVerbs, type Verb, type VerbPick } from './verbs';

const noop = () => {};

const PICK: VerbPick = {
	kind: 'tag',
	plural: 'tags',
	ask: async () => ({ choices: [], more: 0 }),
	pick: async () => 'landed'
};

const FILE: FileVerbHandlers = {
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
	keepLocal: noop,
	keepFromSwaps: noop,
	remove: noop
};

const WALL: EntityVerbHandlers = {
	rename: noop,
	tag: PICK,
	favorite: noop,
	pin: noop,
	rate: noop,
	enrich: noop,
	lookUp: noop,
	keepLocal: noop,
	keepFromSwaps: noop,
	share: noop,
	hide: noop,
	merge: noop,
	remove: noop
};

const fileMenu = menuVerbs(
	fileVerbs(
		{
			isAdmin: true,
			canSave: true,
			showingHidden: false,
			count: 1,
			canMove: true,
			canCompress: true,
			handlers: FILE
		},
		{ label: () => 'Save', icon: () => 'download' as const }
	)
);
const wallMenu = menuVerbs(entityVerbs({ isAdmin: true, handlers: WALL }));

const guestFileMenu = menuVerbs(
	fileVerbs(
		{
			isAdmin: false,
			canSave: true,
			showingHidden: false,
			count: 1,
			canMove: false,
			canCompress: false,
			handlers: FILE
		},
		{ label: () => 'Save', icon: () => 'download' as const }
	)
);
const guestWallMenu = menuVerbs(entityVerbs({ isAdmin: false, handlers: WALL }));

const WORDED_APART = new Set(['delete']);

function byId(verbs: readonly Verb[]): Map<string, Verb> {
	return new Map(flatVerbs(verbs).map((verb) => [verb.id, verb]));
}

describe("a file's menu and a wall's menu", () => {
	it('open with the same row', () => {
		expect(fileMenu[0]?.id).toBe('add');
		expect(wallMenu[0]?.id).toBe(fileMenu[0]?.id);
		expect(wallMenu[0]?.label).toBe(fileMenu[0]?.label);
	});

	it('both carry the heart, the tag, the pin, the stars, the three enrich rows and sharing', () => {
		const file = byId(fileMenu);
		const shared = [...byId(wallMenu).keys()].filter((id) => file.has(id));
		expect(shared).toEqual(
			expect.arrayContaining([
				'tag',
				'favorite',
				'pin',
				'rate',
				'auto-enrich',
				'enrich',
				'keep-local',
				'keep-from-swaps',
				'share',
				'hide',
				'delete'
			])
		);
	});

	it('say the same words with the same glyph in the same part for every row both carry', () => {
		const file = byId(fileMenu);
		for (const [id, row] of byId(wallMenu)) {
			const twin = file.get(id);
			if (!twin || WORDED_APART.has(id)) continue;
			expect([row.group, row.label, row.icon], id).toEqual([twin.group, twin.label, twin.icon]);
		}
	});

	it('draw the rows both carry in the same order', () => {
		const file = flatVerbs(fileMenu).map((verb) => verb.id);
		const wall = flatVerbs(wallMenu).map((verb) => verb.id);
		expect(wall.filter((id) => file.includes(id))).toEqual(file.filter((id) => wall.includes(id)));
	});
});

describe("a guest's menus", () => {
	it("open Add to on a file with their collections and the heart, worded as an admin's", () => {
		const add = guestFileMenu.find((verb) => verb.id === 'add');
		expect(add?.children?.map((verb) => verb.id)).toEqual(['collect', 'favorite']);
		const heart = byId(guestFileMenu).get('favorite');
		const admins = byId(fileMenu).get('favorite');
		expect([heart?.label, heart?.icon]).toEqual([admins?.label, admins?.icon]);
	});

	it('stand the heart on its own on a wall, in its whole instruction', () => {
		const wall = byId(guestWallMenu).get('favorite');
		expect(wall?.label).toBe('Add to favorites');
		expect(guestWallMenu.map((verb) => verb.id)).not.toContain('add');
	});
});

describe('no menu', () => {
	it('carries a row twice, doors opened', () => {
		for (const [name, menu] of Object.entries({
			fileMenu,
			wallMenu,
			guestFileMenu,
			guestWallMenu
		})) {
			const rows = flatVerbs(menu);
			const ids = rows.map((verb) => verb.id);
			const labels = rows.map((verb) => verb.label);
			expect(new Set(ids).size, `${name}: ${ids.join(', ')}`).toBe(ids.length);
			expect(new Set(labels).size, `${name}: ${labels.join(', ')}`).toBe(labels.length);
		}
	});

	it('keeps a verb its screen took away inside a door', () => {
		const loops = flatVerbs(withoutVerbs(fileMenu, ['tag', 'delete']));
		expect(loops.map((verb) => verb.id)).not.toContain('tag');
		expect(loops.map((verb) => verb.id)).toContain('collect');
		const emptied = withoutVerbs(fileMenu, [
			'assign',
			'site',
			'collect',
			'photo_set',
			'tag',
			'song',
			'favorite'
		]);
		expect(emptied.map((verb) => verb.id)).not.toContain('add');
		expect(readFileSync('src/lib/components/AssetGrid.svelte', 'utf8')).toContain(
			'withoutVerbs(all, hideVerbs)'
		);
	});
});

describe('the rows both menus carry', () => {
	it("are made by the shared builders, never declared again in the file's menu", () => {
		const source = readFileSync('src/lib/grid/verbs.ts', 'utf8');
		for (const row of ["id: 'add'", "id: 'favorite'", "id: 'pin'", "id: 'rate'"]) {
			expect(source, row).not.toContain(row);
		}
		for (const builder of ['addToVerb(', 'favoriteVerb(', 'pinVerb(', 'ratingVerb(']) {
			expect(source, builder).toContain(builder);
		}
	});
});
