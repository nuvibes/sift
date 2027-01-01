import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import {
	barShape,
	barVerbs,
	flatVerbs,
	menuVerbs,
	type VerbPick
} from '$lib/components/common/verbs';
import { entityVerbs, type EntityVerbHandlers } from './verbs';
import { EVERY_BOX } from '$lib/entity/enrichment.svelte';

const NOTHING = () => {};

const TAGS: VerbPick = {
	kind: 'tag',
	plural: 'tags',
	ask: async () => ({ choices: [], more: 0 }),
	pick: async () => 'landed'
};

const EVERYTHING: EntityVerbHandlers = {
	rename: NOTHING,
	tag: TAGS,
	favorite: NOTHING,
	rate: NOTHING,
	share: NOTHING,
	hide: NOTHING,
	merge: NOTHING,
	remove: NOTHING
};

describe('the declared entity verbs reach both surfaces', () => {
	it('offers every verb a wall hands a function for', () => {
		expect(entityVerbs({ isAdmin: true, handlers: EVERYTHING }).map((verb) => verb.id)).toEqual([
			'rename',
			'add',
			'rate',
			'share',
			'hide',
			'merge',
			'delete'
		]);
	});

	it('offers Merge on BOTH surfaces, pointed at one row or at several', () => {
		const all = entityVerbs({ isAdmin: true, handlers: EVERYTHING });

		expect(menuVerbs(all).map((verb) => verb.id)).toContain('merge');
		expect(barVerbs(all).map((verb) => verb.id)).toContain('merge');
	});

	it('keeps Merge away from an account that cannot change the library', () => {
		const asGuest = entityVerbs({ isAdmin: false, handlers: EVERYTHING });

		expect(asGuest.map((verb) => verb.id)).not.toContain('merge');
	});

	it('offers nothing a wall handed no function for', () => {
		const bare = entityVerbs({
			isAdmin: true,
			handlers: { rename: NOTHING, share: NOTHING, hide: NOTHING, remove: NOTHING }
		});
		expect(bare.map((verb) => verb.id)).toEqual(['rename', 'share', 'hide', 'delete']);
	});

	it('gives the bar every verb except the ones that need one row', () => {
		const all = entityVerbs({ isAdmin: true, handlers: EVERYTHING });
		const bar = barVerbs(all).map((verb) => verb.id);
		const menu = flatVerbs(menuVerbs(all)).map((verb) => verb.id);

		expect([...menu].sort()).toEqual(
			flatVerbs(all)
				.map((verb) => verb.id)
				.sort()
		);
		const missing = menu.filter((id) => !bar.includes(id));
		expect(missing).toEqual(
			flatVerbs(all)
				.filter((verb) => verb.singleOnly)
				.map((verb) => verb.id)
		);

		expect(missing).toEqual(['rename']);
	});

	it('takes the same verbs away from a guest on both surfaces', () => {
		const asGuest = entityVerbs({ isAdmin: false, handlers: EVERYTHING });
		const bar = new Set(barVerbs(asGuest).map((verb) => verb.id));
		for (const verb of menuVerbs(asGuest)) {
			if (verb.singleOnly) continue;
			expect(bar.has(verb.id), `${verb.id} is in the menu but not the bar`).toBe(true);
		}
		expect(asGuest.map((verb) => verb.id)).toContain('hide');
		expect(asGuest.map((verb) => verb.id)).not.toContain('delete');
		expect(asGuest.map((verb) => verb.id)).not.toContain('share');
		expect(asGuest.map((verb) => verb.id)).not.toContain('tag');
	});

	it('puts the stars behind a press, the same as the file grid', () => {
		const rate = entityVerbs({ isAdmin: true, handlers: EVERYTHING }).find(
			(verb) => verb.id === 'rate'
		);
		expect(rate?.stars).toBe(true);
		expect(rate?.flyout).toBe(true);
	});

	it('draws the Tag row as the list on the bar and the menu alike, with no sheet beside it', () => {
		const verbs = entityVerbs({ isAdmin: true, handlers: EVERYTHING });
		const tag = flatVerbs(verbs).find((verb) => verb.id === 'tag');
		expect(tag?.pick).toBe(TAGS);
		expect(tag?.run).toBeUndefined();
		const onBar = flatVerbs(barVerbs(verbs)).find((verb) => verb.id === 'tag');
		expect(onBar?.pick).toBe(TAGS);
	});

	it('opens with the door a file menu opens with, holding the tag and the heart', () => {
		const all = menuVerbs(entityVerbs({ isAdmin: true, handlers: EVERYTHING }));
		expect(all[0].id).toBe('add');
		expect(all[0].label).toBe('Add to');
		expect(all[0].children?.map((verb) => verb.id)).toEqual(['tag', 'favorite']);
		expect(all[0].children?.find((verb) => verb.id === 'favorite')?.label).toBe('Favorites');
	});

	it('gives the heart a row of its own where there is nothing else to put the thing on', () => {
		const asGuest = entityVerbs({ isAdmin: false, handlers: EVERYTHING });
		expect(asGuest.map((verb) => verb.id)).not.toContain('add');
		expect(asGuest.find((verb) => verb.id === 'favorite')?.label).toBe('Add to favorites');
	});

	it('says Remove from favorites where everything is one already', () => {
		const hearted = entityVerbs({ isAdmin: false, favorite: true, handlers: EVERYTHING });
		expect(hearted.find((verb) => verb.id === 'favorite')?.label).toBe('Remove from favorites');
		const inside = entityVerbs({ isAdmin: true, favorite: true, handlers: EVERYTHING });
		const door = inside.find((verb) => verb.id === 'add');
		expect(door?.children?.find((verb) => verb.id === 'favorite')?.label).toBe(
			'Remove from favorites'
		);
	});

	it('points the hide verb the other way where everything is already hidden', () => {
		const inHidden = entityVerbs({ isAdmin: true, showingHidden: true, handlers: EVERYTHING });
		expect(inHidden.find((verb) => verb.id === 'hide')?.label).toBe('Unhide');
	});
});

describe('no wall writes a verb of its own', () => {
	const SURFACES: { what: string; path: string; renderer: string }[] = [
		{
			what: 'the shared bar',
			path: 'src/lib/components/entity/EntitySelectionBar.svelte',
			renderer: '<VerbButtons'
		},
		{
			what: 'the People wall',
			path: 'src/routes/people/+page.svelte',
			renderer: '<VerbMenuItems'
		},
		{
			what: 'the Sites wall',
			path: 'src/routes/sites/+page.svelte',
			renderer: '<VerbMenuItems'
		},
		{
			what: 'the Collections wall',
			path: 'src/routes/collections/+page.svelte',
			renderer: '<VerbMenuItems'
		},
		{ what: 'the Tags wall', path: 'src/routes/tags/+page.svelte', renderer: '<VerbMenuItems' }
	];

	it.each(SURFACES)('$what renders the declared list', ({ path, renderer }) => {
		const source = readFileSync(path, 'utf8');
		expect(source).toContain(renderer);
	});

	it.each(SURFACES.slice(1))('$what writes no menu row of its own', ({ path }) => {
		const source = readFileSync(path, 'utf8');
		expect(source, 'a row was written into this wall instead of declared as a verb').not.toMatch(
			/<ContextMenuItem/
		);
	});

	it('the shared bar writes no button of its own', () => {
		const source = readFileSync(SURFACES[0].path, 'utf8');
		expect(source).not.toMatch(/<button/);
	});

	it('checks every wall there is', () => {
		const walls = ['people', 'sites', 'collections', 'tags'].filter((name) =>
			readFileSync(`src/routes/${name}/+page.svelte`, 'utf8').includes('<EntitySelectionBar')
		);
		expect(SURFACES.length).toBe(walls.length + 1);
	});
});

describe('the pin verb', () => {
	const PINNABLE: EntityVerbHandlers = { pin: NOTHING };

	it('is offered to everybody, not only an admin', () => {
		const ids = entityVerbs({ isAdmin: false, handlers: PINNABLE }).map((verb) => verb.id);
		expect(ids).toEqual(['pin']);
	});

	it('says Pin on something that is not pinned, and Unpin on something that is', () => {
		const off = entityVerbs({ isAdmin: true, handlers: PINNABLE })[0];
		const on = entityVerbs({ isAdmin: true, pinned: true, handlers: PINNABLE })[0];
		expect(off.label).toBe('Pin');
		expect(on.label).toBe('Unpin');
	});

	it('turns the icon over with the label', () => {
		expect(entityVerbs({ isAdmin: true, handlers: PINNABLE })[0].icon).toBe('keep');
		expect(entityVerbs({ isAdmin: true, pinned: true, handlers: PINNABLE })[0].icon).toBe(
			'keep_off'
		);
	});

	it('asks for the OPPOSITE of what they are, rather than toggling each row', () => {
		const asked: boolean[] = [];
		const verbs = entityVerbs({
			isAdmin: true,
			pinned: true,
			handlers: { pin: (_ids, wanted) => asked.push(wanted) }
		});
		verbs[0].run?.(['a', 'b']);
		expect(asked).toEqual([false]);
	});

	it('is not offered at all on a wall that hands over no pin', () => {
		expect(entityVerbs({ isAdmin: true, handlers: EVERYTHING }).map((v) => v.id)).not.toContain(
			'pin'
		);
	});
});

describe('a subject kept local', () => {
	const ENRICHING: EntityVerbHandlers = { enrich: NOTHING, lookUp: NOTHING, keepLocal: NOTHING };

	it('greys BOTH enrich rows and says why under each', () => {
		const verbs = entityVerbs({
			isAdmin: true,
			enrichRefused: true,
			enrichWhy: 'Kept local',
			handlers: ENRICHING
		});
		for (const id of ['auto-enrich', 'enrich']) {
			const row = verbs.find((verb) => verb.id === id);
			expect(row?.disabled, id).toBe(true);
			expect(row?.why, id).toBe('Kept local');
		}
	});

	it('takes the flyout away with the press, so a box cannot be asked one level down', () => {
		const verbs = entityVerbs({
			isAdmin: true,
			enrichRefused: true,
			enrichBoxes: [{ word: 'stashdb', name: 'StashDB' }],
			handlers: ENRICHING
		});
		expect(verbs.find((verb) => verb.id === 'auto-enrich')?.children).toBeUndefined();
	});

	it('hands each Auto-enrich row its own box on, so a per-box row asks that box', () => {
		const asked: (string | undefined)[] = [];
		const verbs = entityVerbs({
			isAdmin: true,
			enrichBoxes: [{ word: 'stashdb', name: 'StashDB' }],
			handlers: { ...ENRICHING, enrich: (_ids, box) => asked.push(box) }
		});
		for (const row of verbs.find((verb) => verb.id === 'auto-enrich')?.children ?? []) {
			row.run?.(['p1']);
		}
		expect(asked).toEqual([EVERY_BOX, 'stashdb']);
		const named = barShape(verbs).named.map((verb) => verb.id);
		expect(named).toEqual(expect.arrayContaining(['auto-enrich', 'enrich']));
	});

	it('still offers the switch, reversed, because that is the way back', () => {
		const verbs = entityVerbs({
			isAdmin: true,
			keptLocal: true,
			enrichRefused: true,
			handlers: ENRICHING
		});
		const row = verbs.find((verb) => verb.id === 'keep-local');
		expect(row?.label).toBe('Allow enrichment');
		expect(row?.disabled).toBeUndefined();
	});

	it('greys nothing where nothing refuses it', () => {
		const verbs = entityVerbs({ isAdmin: true, handlers: ENRICHING });
		expect(verbs.filter((verb) => verb.disabled)).toEqual([]);
		expect(verbs.find((verb) => verb.id === 'keep-local')?.label).toBe("Don't enrich");
	});
});

describe("Don't swap", () => {
	it("is an admin row beside Don't enrich, and names the way back once kept out", () => {
		const handlers: EntityVerbHandlers = { keepLocal: NOTHING, keepFromSwaps: NOTHING };
		const offered = entityVerbs({ isAdmin: true, handlers });
		const row = offered.find((verb) => verb.id === 'keep-from-swaps');
		expect(row?.label).toBe("Don't swap");
		expect(row?.group).toBe(offered.find((verb) => verb.id === 'keep-local')?.group);
		const kept = entityVerbs({ isAdmin: true, keptFromSwaps: true, handlers });
		expect(kept.find((verb) => verb.id === 'keep-from-swaps')?.label).toBe('Allow swapping');
		expect(entityVerbs({ isAdmin: false, handlers }).map((verb) => verb.id)).not.toContain(
			'keep-from-swaps'
		);
	});

	it('passes the state it should become', () => {
		const asked: boolean[] = [];
		const handlers: EntityVerbHandlers = { keepFromSwaps: (_ids, kept) => asked.push(kept) };
		entityVerbs({ isAdmin: true, handlers })
			.find((verb) => verb.id === 'keep-from-swaps')
			?.run?.(['p1']);
		entityVerbs({ isAdmin: true, keptFromSwaps: true, handlers })
			.find((verb) => verb.id === 'keep-from-swaps')
			?.run?.(['p1']);
		expect(asked).toEqual([true, false]);
	});
});

describe('Merge is on the bar rather than behind More', () => {
	it("names Merge among the bar's drawn verbs for an admin", () => {
		const shape = barShape(entityVerbs({ isAdmin: true, handlers: EVERYTHING }));
		expect(shape.named.map((verb) => verb.id)).toContain('merge');
		expect(shape.rest.map((verb) => verb.id)).not.toContain('merge');
	});

	it('offers it to nobody who cannot merge', () => {
		const shape = barShape(entityVerbs({ isAdmin: false, handlers: EVERYTHING }));
		expect(shape.named.map((verb) => verb.id)).not.toContain('merge');
		expect(shape.rest.map((verb) => verb.id)).not.toContain('merge');
	});
});

describe('Add to filter', () => {
	const added: [string[], boolean][] = [];
	const FILTERING: EntityVerbHandlers = {
		filter: { add: (ids, all) => added.push([ids, all]), several: true }
	};
	const shapeOf = (count: number, several = true) =>
		entityVerbs({
			isAdmin: false,
			count,
			handlers: { filter: { ...FILTERING.filter!, several } }
		}).find((verb) => verb.id === 'filter');

	it('is one press for any of them over one pick, for a guest too', () => {
		const one = shapeOf(1);
		expect(one).toMatchObject({ label: 'Add to filter', icon: 'filter_alt', primary: true });
		expect(one?.children).toBeUndefined();
		one?.run?.(['a']);
		expect(added.at(-1)).toEqual([['a'], false]);
		expect(shapeOf(1, true)?.children).toBeUndefined();
	});

	it('offers any of them first and all of them second, from two picks', () => {
		const door = shapeOf(2);
		expect(door?.children?.map((row) => row.label)).toEqual([
			'Add any of your selection',
			'Add all of your selection'
		]);
		door?.children?.[0].run?.(['a', 'b']);
		expect(added.at(-1)).toEqual([['a', 'b'], false]);
		door?.children?.[1].run?.(['a', 'b']);
		expect(added.at(-1)).toEqual([['a', 'b'], true]);
	});

	it('offers no "all of them" where a file carries one of the kind', () => {
		expect(shapeOf(3, false)?.children).toBeUndefined();
	});

	it('is not offered where the wall hands no handler', () => {
		expect(entityVerbs({ isAdmin: true, count: 2, handlers: {} })).toEqual([]);
	});
});
