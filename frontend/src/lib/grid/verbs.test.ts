import { readFileSync } from 'node:fs';
import { describe, expect, it } from 'vitest';
import { barShape, menuGroups, VERB_GROUPS, type VerbPick } from '$lib/components/common/verbs';
import { entityVerbs } from '$lib/components/entity/verbs';
import { EVERY_BOX } from '$lib/entity/enrichment.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import {
	barVerbs,
	fileVerbs,
	flatVerbs,
	menuVerbs,
	NO_WRITABLE_FOLDER,
	runNowVerb,
	type FileVerbHandlers,
	type Verb
} from './verbs';

const NOTHING = () => {};

const PICK: VerbPick = {
	kind: 'tag',
	plural: 'tags',
	ask: async () => ({ choices: [], more: 0 }),
	pick: async () => 'landed'
};

const HANDLERS: FileVerbHandlers = {
	tag: PICK,
	rename: NOTHING,
	collect: PICK,
	assign: PICK,
	site: PICK,
	photoSet: PICK,
	song: PICK,
	favorite: NOTHING,
	pin: NOTHING,
	rate: NOTHING,
	move: NOTHING,
	share: NOTHING,
	hide: NOTHING,
	save: NOTHING,
	link: NOTHING,
	autoEnrich: NOTHING,
	enrich: NOTHING,
	compress: NOTHING,
	edit: NOTHING,
	gif: NOTHING,
	remove: NOTHING
};

const SAVING = {
	label: (_type: string, count: number) => (count === 1 ? 'Save' : 'Save all'),
	icon: () => 'download' as const
};

function verbsFor(overrides: Partial<Parameters<typeof fileVerbs>[0]> = {}): Verb[] {
	return fileVerbs(
		{
			isAdmin: true,
			canSave: true,
			showingHidden: false,
			count: 3,
			canMove: true,
			canCompress: true,
			handlers: HANDLERS,
			...overrides
		},
		SAVING
	);
}

describe('the declared verbs reach both surfaces', () => {
	it('offers everything the definition of done names', () => {
		expect(verbsFor().map((verb) => verb.id)).toEqual([
			'add',
			'pin',
			'rate',
			'link',
			'save',
			'move',
			'rename',
			'compress',
			'auto-enrich',
			'enrich',
			'share',
			'hide',
			'delete'
		]);
	});

	it('gives the bar every verb except the ones that need one file', () => {
		const all = verbsFor();
		const bar = barVerbs(all).map((verb) => verb.id);
		const menu = flatVerbs(menuVerbs(all)).map((verb) => verb.id);

		expect([...menu].sort()).toEqual(
			flatVerbs(all)
				.map((verb) => verb.id)
				.sort()
		);
		const missing = menu.filter((id) => !bar.includes(id));
		const excused = flatVerbs(all)
			.filter((verb) => verb.singleOnly)
			.map((verb) => verb.id);
		expect(missing).toEqual(excused);

		expect(missing).toEqual(['link']);
	});

	it('puts every place a file can go under one row, tagging included', () => {
		const group = verbsFor().find((verb) => verb.id === 'add');
		expect(group?.label).toBe('Add to');
		expect(group?.children?.map((child) => child.id)).toEqual([
			'assign',
			'site',
			'collect',
			'photo_set',
			'tag',
			'song',
			'favorite'
		]);
		expect(group?.run, 'a row that both opens out and acts would act on the way past').toBe(
			undefined
		);
		for (const place of (group?.children ?? []).filter((child) => child.id !== 'favorite')) {
			expect(place.pick, place.id).toBe(PICK);
			expect(place.run, place.id).toBeUndefined();
		}
		expect(verbsFor().some((verb) => verb.id === 'tag')).toBe(false);
	});

	it('words a grouped verb on the bar as the path a menu would have made you walk', () => {
		const bar = barVerbs(verbsFor());
		expect(bar.find((verb) => verb.id === 'assign')?.label).toBe('Add to Person');
		expect(bar.find((verb) => verb.id === 'collect')?.label).toBe('Add to Collection');
		expect(bar.map((verb) => verb.id)).not.toContain('add');
	});

	it('still keeps a one-file verb off the bar when it is inside a group', () => {
		const grouped: Verb[] = [
			{
				id: 'add',
				label: 'Add to',
				icon: 'add',
				children: [
					{ id: 'assign', label: 'Person', icon: 'person', run: NOTHING },
					{ id: 'link', label: 'Link', icon: 'link', singleOnly: true, run: NOTHING }
				]
			}
		];
		expect(barVerbs(grouped).map((verb) => verb.id)).toEqual(['assign']);
	});

	it('greys compress with its reason where Sift may not write, rather than leaving it out', () => {
		const compress = verbsFor({ canCompress: false }).find((verb) => verb.id === 'compress');
		expect(compress?.disabled).toBe(true);
		expect(compress?.why).toBe(NO_WRITABLE_FOLDER);
		expect(verbsFor().find((verb) => verb.id === 'compress')?.disabled).toBeUndefined();
	});

	it('leaves compress out for a guest', () => {
		const asGuest = verbsFor({ isAdmin: false, canCompress: true });
		expect(asGuest.map((verb) => verb.id)).not.toContain('compress');
	});

	it('offers compress on the bar as well as the menu', () => {
		const all = verbsFor();
		expect(barVerbs(all).map((verb) => verb.id)).toContain('compress');
	});

	it('puts the rating behind a press, on both surfaces', () => {
		const rate = verbsFor().find((verb) => verb.id === 'rate');
		expect(rate?.stars).toBe(true);
		expect(rate?.flyout).toBe(true);
	});

	it('takes the same verbs away from a guest on both surfaces', () => {
		const asGuest = verbsFor({ isAdmin: false });
		const bar = new Set(barVerbs(asGuest).map((verb) => verb.id));
		for (const verb of flatVerbs(menuVerbs(asGuest))) {
			if (verb.singleOnly) continue;
			expect(bar.has(verb.id), `${verb.id} is in the menu but not the bar`).toBe(true);
		}
		expect(asGuest.map((verb) => verb.id)).not.toContain('delete');
		expect(asGuest.map((verb) => verb.id)).not.toContain('move');
	});

	it('leaves Move out where there is nowhere to move to', () => {
		expect(verbsFor({ canMove: false }).map((verb) => verb.id)).not.toContain('move');
	});

	function heartOf(overrides: Partial<Parameters<typeof fileVerbs>[0]> = {}): Verb | undefined {
		return flatVerbs(verbsFor(overrides)).find((verb) => verb.id === 'favorite');
	}

	it('says which way the heart goes only when it is pointed at one file', () => {
		expect(
			heartOf({ subject: { media_type: 'video', favorite: true, concealed: false } })?.label
		).toBe('Remove from favorites');
		expect(heartOf()?.label).toBe('Favorites');
	});

	it('says the heart goes off when every file in the set is already a favorite', () => {
		expect(heartOf({ allFavorite: true })?.label).toBe('Remove from favorites');
		expect(heartOf({ allFavorite: false })?.label).toBe('Favorites');
	});

	it('does not put "Add to" in front of the heart when it reverses', () => {
		expect(heartOf()?.label).toBe('Favorites');
		expect(heartOf({ allFavorite: true })?.label).toBe('Remove from favorites');
		expect(flatVerbs(verbsFor()).find((verb) => verb.id === 'assign')?.label).toBe('Add to Person');
	});

	it('gives a guest an Add to of their own collections and their favorites, and nothing else', () => {
		const asGuest = verbsFor({ isAdmin: false });
		const add = asGuest.find((verb) => verb.id === 'add');
		expect(add?.children?.map((child) => child.id)).toEqual(['collect', 'favorite']);
		expect(add?.children?.[0].pick).toBe(PICK);
		expect(asGuest.map((verb) => verb.id)).not.toContain('favorite');
		expect(heartOf({ isAdmin: false })?.label).toBe('Favorites');
		expect(flatVerbs(asGuest).find((verb) => verb.id === 'collect')?.label).toBe(
			'Add to Collection'
		);
	});

	it('calls it Trim over a clip and Modify over a photograph', () => {
		const clip = verbsFor({
			count: 1,
			subject: { media_type: 'video', favorite: false, concealed: false }
		});
		const photograph = verbsFor({
			count: 1,
			subject: { media_type: 'image', favorite: false, concealed: false }
		});

		expect(clip.find((verb) => verb.id === 'edit')?.label).toBe('Trim');
		expect(photograph.find((verb) => verb.id === 'edit')?.label).toBe('Modify');
	});
});

describe('neither surface writes a verb of its own', () => {
	const GRID = readFileSync('src/lib/components/AssetGrid.svelte', 'utf8');

	function barMarkup(source: string): string {
		const start = source.indexOf('<ActionBar');
		const end = source.indexOf('</ActionBar>', start);
		expect(start, 'the grid has no action bar').toBeGreaterThan(-1);
		expect(end, 'the action bar is not closed').toBeGreaterThan(start);
		return source.slice(start, end);
	}

	function menuMarkup(source: string): string {
		const start = source.indexOf('{#snippet items()}');
		const end = source.indexOf('{/snippet}', start);
		expect(start, 'the grid has no tile menu').toBeGreaterThan(-1);
		return source.slice(start, end);
	}

	it('renders the bar from the declared list and nothing else', () => {
		const bar = barMarkup(GRID);
		expect(bar).toContain('<VerbButtons');
		expect(bar, 'a button was written into the bar instead of declared as a verb').not.toMatch(
			/<button/
		);
	});

	it('renders the menu from the declared list and nothing else', () => {
		const menu = menuMarkup(GRID);
		expect(menu).toContain('<VerbMenuItems');
		expect(menu, 'a row was written into the menu instead of declared as a verb').not.toMatch(
			/<ContextMenuItem/
		);
	});

	it('finds the markup it claims to be checking', () => {
		expect(barMarkup(GRID).length).toBeGreaterThan(40);
		expect(menuMarkup(GRID).length).toBeGreaterThan(40);
	});
});

describe('the two verbs that change a disk ask before they run', () => {
	const HOST = readFileSync('src/lib/components/common/FileVerbs.svelte', 'utf8');

	it('sends Move to the sheet, never straight to the action', () => {
		expect(HOST).toMatch(/move:\s*\(ids: string\[\]\) => void askToMove\(ids\)/);
		const calls = [...HOST.matchAll(/actions\.move\(/g)];
		expect(calls, 'the move action is called from more than one place').toHaveLength(1);
		const confirm = HOST.slice(HOST.indexOf('<MoveDialog'));
		expect(confirm).toContain('actions.move(');
	});

	it('sends Delete to the sheet, never straight to the action', () => {
		expect(HOST).toMatch(/remove:\s*\(ids: string\[\]\) => askToDelete\(ids\)/);
		const calls = [...HOST.matchAll(/actions\.remove\(/g)];
		expect(calls, 'the delete action is called from more than one place').toHaveLength(1);
	});

	it('names a count in the question', () => {
		const sheet = readFileSync('src/lib/components/MoveDialog.svelte', 'utf8');
		expect(sheet).toMatch(/Move \$\{counted\(count\)\} files/);
	});
});

describe('a menu opened inside a selection', () => {
	const GRID = readFileSync('src/lib/components/AssetGrid.svelte', 'utf8');
	const WALLS = [
		'src/routes/people/+page.svelte',
		'src/routes/sites/+page.svelte',
		'src/routes/collections/+page.svelte',
		'src/routes/tags/+page.svelte'
	];

	it('tells the renderer which row it was opened on', () => {
		expect(GRID).toMatch(/<VerbMenuItems[\s\S]{0,200}?subjectId=/);
		for (const wall of WALLS) {
			const source = readFileSync(wall, 'utf8');
			expect(source, `${wall} does not say which row its menu was opened on`).toMatch(
				/<VerbMenuItems[\s\S]{0,200}?subjectId=/
			);
		}
	});
});

describe('which way the hide verb points', () => {
	function hideVerb(overrides: Partial<Parameters<typeof fileVerbs>[0]> = {}) {
		return verbsFor(overrides).find((verb) => verb.id === 'hide');
	}

	it('offers to hide on an ordinary wall', () => {
		expect(hideVerb()?.label).toBe('Hide');
		expect(hideVerb()?.icon).toBe('visibility_off');
	});

	it('offers to unhide on the screen that shows hidden files', () => {
		expect(hideVerb({ showingHidden: true })?.label).toBe('Unhide');
		expect(hideVerb({ showingHidden: true })?.icon).toBe('visibility');
	});

	it('offers to unhide when everything picked is already hidden, wherever it is', () => {
		expect(hideVerb({ allHidden: true })?.label).toBe('Unhide');
		expect(hideVerb({ allHidden: true })?.icon).toBe('visibility');
	});

	it('offers the PIN, never Hide, on a locked tile', () => {
		let asked = 0;
		const locked = verbsFor({
			allLocked: true,
			count: 1,
			handlers: { ...HANDLERS, unlock: () => (asked += 1) }
		});
		expect(locked.find((verb) => verb.id === 'hide')).toBeUndefined();
		const unlock = locked.find((verb) => verb.id === 'unlock');
		expect([unlock?.label, unlock?.icon]).toEqual(['Unlock', 'lock']);
		unlock?.run?.(['f1']);
		expect(asked).toBe(1);

		const mute = verbsFor({ allLocked: true, count: 1 });
		expect(mute.filter((verb) => verb.id === 'hide' || verb.id === 'unlock')).toEqual([]);
	});

	it('offers both ways when only some of what is picked is hidden', () => {
		const ways = (overrides: Partial<Parameters<typeof fileVerbs>[0]>) =>
			verbsFor({ handlers: { ...HANDLERS, unhide: NOTHING }, ...overrides })
				.filter((verb) => verb.id === 'hide' || verb.id === 'unhide')
				.map((verb) => verb.label);
		expect(ways({ someHidden: true })).toEqual(['Hide', 'Unhide']);
		expect(ways({ someHidden: true, allHidden: true })).toEqual(['Unhide']);
		expect(ways({ someHidden: true, showingHidden: true })).toEqual(['Unhide']);
		expect(ways({})).toEqual(['Hide']);
	});

	it('keeps Hide as the first of the two', () => {
		expect(hideVerb({ allHidden: false })?.label).toBe('Hide');
	});
});

describe('one file is edited, a selection is compressed', () => {
	const A_PHOTOGRAPH = { media_type: 'image', favorite: false, concealed: false };
	const AN_ANIMATION = { media_type: 'gif', favorite: false, concealed: false };

	it('offers Edit on a menu opened over one file', () => {
		const ids = verbsFor({ count: 1, subject: A_PHOTOGRAPH }).map((verb) => verb.id);
		expect(ids).toContain('edit');
		expect(ids).not.toContain('compress');
	});

	it('offers one clip all three: Edit, Create GIF and Compress, as its own screen draws them', () => {
		const A_CLIP_HERE = { media_type: 'video', favorite: false, concealed: false };
		const ids = verbsFor({ count: 1, subject: A_CLIP_HERE }).map((verb) => verb.id);
		expect(ids.filter((id) => ['edit', 'gif', 'compress'].includes(id))).toEqual([
			'edit',
			'gif',
			'compress'
		]);
	});

	it('offers a phone Compress on a clip, and neither Trim nor Create GIF', () => {
		const A_CLIP_HERE = { media_type: 'video', favorite: false, concealed: false };
		phoneWidth.yes = true;
		try {
			const ids = verbsFor({ count: 1, subject: A_CLIP_HERE }).map((verb) => verb.id);
			expect(ids).toContain('compress');
			expect(ids).not.toContain('edit');
			expect(ids).not.toContain('gif');
		} finally {
			phoneWidth.yes = false;
		}
	});

	it('keeps Compress over a selection', () => {
		const ids = verbsFor({ count: 12, subject: A_PHOTOGRAPH }).map((verb) => verb.id);
		expect(ids).toContain('compress');
		expect(ids).not.toContain('edit');
	});

	it('keeps Compress on the bar, which never addresses one file in particular', () => {
		const ids = verbsFor({ count: 1, subject: null }).map((verb) => verb.id);
		expect(ids).toContain('compress');
		expect(ids).not.toContain('edit');
	});

	it('keeps Compress over a single GIF', () => {
		const ids = verbsFor({ count: 1, subject: AN_ANIMATION }).map((verb) => verb.id);
		expect(ids).toContain('compress');
		expect(ids).not.toContain('edit');
	});

	it('greys Edit with its reason where Sift may not write, and leaves it out for a guest', () => {
		const edit = verbsFor({ count: 1, subject: A_PHOTOGRAPH, canCompress: false }).find(
			(verb) => verb.id === 'edit'
		);
		expect(edit?.disabled).toBe(true);
		expect(edit?.why).toBe(NO_WRITABLE_FOLDER);
		expect(
			verbsFor({ count: 1, subject: A_PHOTOGRAPH, isAdmin: false }).map((verb) => verb.id)
		).not.toContain('edit');
	});

	it('keeps Edit off the bar even if it is somehow declared there', () => {
		const all = verbsFor({ count: 1, subject: A_PHOTOGRAPH });
		expect(all.find((verb) => verb.id === 'edit')?.singleOnly).toBe(true);
		expect(barVerbs(all).map((verb) => verb.id)).not.toContain('edit');
	});
});

describe('making a GIF, a row of its own beside Trim', () => {
	const A_CLIP = { media_type: 'video', favorite: false, concealed: false };
	const A_PHOTOGRAPH = { media_type: 'image', favorite: false, concealed: false };
	const AN_ANIMATION = { media_type: 'gif', favorite: false, concealed: false };

	it('is offered beside Trim, over one video', () => {
		const all = verbsFor({ count: 1, subject: A_CLIP });
		expect(all.map((verb) => verb.id)).toContain('gif');
		expect(all.find((verb) => verb.id === 'gif')?.label).toBe('Create GIF');
		expect(all.find((verb) => verb.id === 'edit')?.label).toBe('Trim');
	});

	it('is offered nowhere Trim is not', () => {
		for (const context of [
			{ count: 12, subject: A_CLIP },
			{ count: 1, subject: A_PHOTOGRAPH },
			{ count: 1, subject: AN_ANIMATION },
			{ count: 1, subject: null },
			{ count: 1, subject: A_CLIP, isAdmin: false }
		]) {
			expect(
				verbsFor(context).map((verb) => verb.id),
				JSON.stringify(context)
			).not.toContain('gif');
		}
	});

	it('is drawn greyed with its reason where Sift may not write, as Trim is', () => {
		const gif = verbsFor({ count: 1, subject: A_CLIP, canCompress: false }).find(
			(verb) => verb.id === 'gif'
		);
		expect(gif?.disabled).toBe(true);
		expect(gif?.why).toBe(NO_WRITABLE_FOLDER);
	});

	it('is absent where the surface cannot open the editor in a mode', () => {
		const { gif: _gif, ...without } = HANDLERS;
		expect(
			verbsFor({ count: 1, subject: A_CLIP, handlers: without }).map((verb) => verb.id)
		).not.toContain('gif');
	});

	it('stays off the bar, which never addresses one file in particular', () => {
		const all = verbsFor({ count: 1, subject: A_CLIP });
		expect(all.find((verb) => verb.id === 'gif')?.singleOnly).toBe(true);
		expect(barVerbs(all).map((verb) => verb.id)).not.toContain('gif');
	});
});

describe('the files similar to this one, a way onwards from one file', () => {
	const A_CLIP = { media_type: 'video', favorite: false, concealed: false };
	const A_LOCKED_TILE = { media_type: 'video', favorite: false, concealed: true };
	const OFFERING = { ...HANDLERS, similar: NOTHING };

	it('is offered on one file under the strip name, as a place to go', () => {
		const row = verbsFor({ count: 1, subject: A_CLIP, handlers: OFFERING }).find(
			(verb) => verb.id === 'similar'
		);
		expect(row?.label).toBe('Show similar');
		expect(row?.group).toBe('open');
		expect(row?.icon).toBe('image_search');
	});

	it('stays off the bar, which never addresses one file in particular', () => {
		const all = verbsFor({ count: 1, subject: A_CLIP, handlers: OFFERING });
		expect(all.find((verb) => verb.id === 'similar')?.singleOnly).toBe(true);
		expect(barVerbs(all).map((verb) => verb.id)).not.toContain('similar');
	});

	it('is absent on a locked tile, and where the surface cannot leave for a wall', () => {
		expect(
			verbsFor({ count: 1, subject: A_LOCKED_TILE, handlers: OFFERING }).map((verb) => verb.id)
		).not.toContain('similar');
		expect(verbsFor({ count: 1, subject: A_CLIP }).map((verb) => verb.id)).not.toContain('similar');
	});
});

describe('a file nothing may be asked about', () => {
	it('greys Enrich and says why, and leaves the switch reading what it would do', () => {
		const verbs = verbsFor({
			enrichRefused: true,
			enrichWhy: 'Kept local by something this file belongs to',
			keptLocal: false,
			handlers: { ...HANDLERS, keepLocal: NOTHING }
		});
		for (const id of ['auto-enrich', 'enrich']) {
			const enrich = verbs.find((verb) => verb.id === id);
			expect(enrich?.disabled, id).toBe(true);
			expect(enrich?.why, id).toBe('Kept local by something this file belongs to');
		}
		expect(verbs.find((verb) => verb.id === 'keep-local')?.label).toBe("Don't enrich");
	});

	it('takes the box flyout away with it', () => {
		const verbs = verbsFor({
			enrichRefused: true,
			enrichBoxes: [{ word: 'stashdb', name: 'StashDB' }]
		});
		expect(verbs.find((verb) => verb.id === 'auto-enrich')?.children).toBeUndefined();
	});

	it('leaves the row pressable where nothing refuses it', () => {
		const verbs = verbsFor();
		expect(verbs.find((verb) => verb.id === 'enrich')?.disabled).toBeUndefined();
		expect(verbs.find((verb) => verb.id === 'auto-enrich')?.disabled).toBeUndefined();
	});
});

describe('enriching files', () => {
	const BOXES = [
		{ word: 'stashdb', name: 'StashDB' },
		{ word: 'fansdb', name: 'FansDB' }
	];

	it('hands each flyout row its own box, and "All stash-boxes" says every box', () => {
		const asked: (string | undefined)[] = [];
		const verbs = verbsFor({
			enrichBoxes: BOXES,
			handlers: { ...HANDLERS, autoEnrich: (_ids, box) => asked.push(box) }
		});
		const rows = verbs.find((verb) => verb.id === 'auto-enrich')?.children ?? [];
		expect(rows.map((row) => row.label)).toEqual(['All stash-boxes', 'StashDB', 'FansDB']);
		for (const row of rows) row.run?.(['a1']);
		expect(asked).toEqual([EVERY_BOX, 'stashdb', 'fansdb']);
	});

	it('asks what Settings says with no list, which is a press naming no box', () => {
		const asked: (string | undefined)[] = [];
		const verbs = verbsFor({
			handlers: { ...HANDLERS, autoEnrich: (_ids, box) => asked.push(box) }
		});
		verbs.find((verb) => verb.id === 'auto-enrich')?.run?.(['a1']);
		expect(asked).toEqual([undefined]);
	});

	it('offers AcoustID under Auto-enrich beside the boxes, and its press asks AcoustID alone', () => {
		const boxes: (string | undefined)[] = [];
		const looked: string[][] = [];
		const verbs = verbsFor({
			enrichBoxes: BOXES,
			songLookup: { word: 'acoustid', name: 'AcoustID' },
			handlers: {
				...HANDLERS,
				autoEnrich: (_ids, box) => boxes.push(box),
				lookUpSongs: (ids) => looked.push(ids)
			}
		});
		const rows = verbs.find((verb) => verb.id === 'auto-enrich')?.children ?? [];
		expect(rows.map((row) => row.label)).toEqual([
			'All stash-boxes',
			'StashDB',
			'FansDB',
			'AcoustID'
		]);
		const acoustid = rows.find((row) => row.label === 'AcoustID');
		expect(acoustid?.icon).toBe('music_note_2');
		acoustid?.run?.(['a1', 'a2']);
		expect(looked).toEqual([['a1', 'a2']]);
		expect(boxes).toEqual([]);
	});

	it('offers Ask AcoustID again right under AcoustID, and its press asks again', () => {
		const again: string[][] = [];
		const verbs = verbsFor({
			songLookup: { word: 'acoustid', name: 'AcoustID' },
			handlers: {
				...HANDLERS,
				lookUpSongs: NOTHING,
				lookUpSongsAgain: (ids) => again.push(ids)
			}
		});
		const rows = verbs.find((verb) => verb.id === 'auto-enrich')?.children ?? [];
		expect(rows.map((row) => row.label)).toEqual([
			'All stash-boxes',
			'AcoustID',
			'Ask AcoustID again'
		]);
		rows.find((row) => row.label === 'Ask AcoustID again')?.run?.(['a1']);
		expect(again).toEqual([['a1']]);
	});

	it('keeps the stash-boxes a row of their own beside AcoustID when no box is listed', () => {
		const verbs = verbsFor({
			songLookup: { word: 'acoustid', name: 'AcoustID' },
			handlers: { ...HANDLERS, lookUpSongs: NOTHING }
		});
		const rows = verbs.find((verb) => verb.id === 'auto-enrich')?.children ?? [];
		expect(rows.map((row) => row.label)).toEqual(['All stash-boxes', 'AcoustID']);
	});

	it('draws no AcoustID row where the screen has no press for it, or the server named none', () => {
		const without = verbsFor({
			enrichBoxes: BOXES,
			songLookup: { word: 'acoustid', name: 'AcoustID' }
		});
		const rows = without.find((verb) => verb.id === 'auto-enrich')?.children ?? [];
		expect(rows.map((row) => row.label)).not.toContain('AcoustID');
		const unnamed = verbsFor({ handlers: { ...HANDLERS, lookUpSongs: NOTHING } });
		expect(unnamed.find((verb) => verb.id === 'auto-enrich')?.children).toBeUndefined();
	});

	it('keeps Auto-enrich and Enrich behind the three dots, never named on the bar', () => {
		const shape = barShape(verbsFor({ enrichBoxes: BOXES }));
		const rest = shape.rest.map((verb) => verb.id);
		expect(rest).toContain('auto-enrich');
		expect(rest).toContain('enrich');
		expect(shape.named.map((verb) => verb.id)).not.toContain('auto-enrich');
	});
});

describe('Run task: the Importing stages, narrowed to what was picked', () => {
	const every = (family: string, label: string) => ({
		key: `${family}:all`,
		label,
		help: 'Every pass below, for these files.'
	});
	const GROUPS = [
		{
			family: 'scan',
			label: 'Scan now',
			every: every('scan', 'Scan all'),
			passes: [{ key: 'details', label: 'File details', help: '' }]
		},
		{
			family: 'generate',
			label: 'Generate now',
			every: every('generate', 'Generate all'),
			passes: [
				{ key: 'thumbnails', label: 'Thumbnails', help: '' },
				{ key: 'previews', label: 'Hover previews', help: '' }
			]
		},
		{
			family: 'identify',
			label: 'Identify now',
			every: every('identify', 'Identify all'),
			passes: []
		}
	];

	it('opens onto each stage by its Settings press, and each stage onto its passes', () => {
		const ran: [string[], string][] = [];
		const verb = runNowVerb(GROUPS, (ids, run) => ran.push([ids, run]));

		expect(verb?.label).toBe('Run task');
		expect(verb?.children?.map((stage) => stage.label)).toEqual(['Scan now', 'Generate now']);
		expect(verb?.children?.map((stage) => stage.icon)).toEqual(['split_scene', 'error_med']);
		const thumbnails = verb?.children?.[1].children?.[1];
		expect(thumbnails?.label).toBe('Thumbnails');

		thumbnails?.run?.(['a', 'b']);
		expect(ran).toEqual([[['a', 'b'], 'thumbnails']]);
	});

	it("puts the stage's every-pass press first, and it names the stage for the server to expand", () => {
		const ran: [string[], string][] = [];
		const verb = runNowVerb(GROUPS, (ids, run) => ran.push([ids, run]));

		expect(verb?.children?.map((stage) => stage.children?.map((row) => row.label))).toEqual([
			['Scan all', 'File details'],
			['Generate all', 'Thumbnails', 'Hover previews']
		]);
		verb?.children?.[1].children?.[0].run?.(['a']);
		expect(ran).toEqual([[['a'], 'generate:all']]);
	});

	it('is offered to an admin, on both surfaces, and only where the server listed something', () => {
		const handlers = { ...HANDLERS, runNow: NOTHING };
		expect(verbsFor({ handlers, runGroups: GROUPS }).map((verb) => verb.id)).toContain('run-now');
		expect(verbsFor({ handlers, runGroups: [] }).map((verb) => verb.id)).not.toContain('run-now');
		expect(
			verbsFor({ isAdmin: false, handlers, runGroups: GROUPS }).map((verb) => verb.id)
		).not.toContain('run-now');

		const all = verbsFor({ handlers, runGroups: GROUPS });
		expect(flatVerbs(all).map((verb) => verb.id)).toContain('run-now:generate:thumbnails');
		const shape = barShape(all);
		expect(shape.rest.map((verb) => verb.id)).toContain('run-now');
		expect(flatVerbs(shape.rest).map((verb) => verb.label)).toContain('Generate now Thumbnails');
	});

	it("wears the stage's glyph filled on the every-pass press, and outlined on the passes", () => {
		const verb = runNowVerb(GROUPS, NOTHING);
		expect(verb?.children?.map((stage) => stage.filled ?? false)).toEqual([false, false]);
		expect(
			verb?.children?.map((stage) =>
				stage.children?.map((row) => [row.label, row.icon, row.filled ?? false])
			)
		).toEqual([
			[
				['Scan all', 'split_scene', true],
				['File details', 'split_scene', false]
			],
			[
				['Generate all', 'error_med', true],
				['Thumbnails', 'error_med', false],
				['Hover previews', 'error_med', false]
			]
		]);
	});

	it('draws nothing at all when no stage has a pass', () => {
		expect(runNowVerb([], NOTHING)).toBeNull();
	});
});

describe('a group inside a group, over a set', () => {
	it('loses a single-only row at every depth, and a group left empty goes with it', () => {
		const deep: Verb[] = [
			{
				id: 'outer',
				label: 'Outer',
				icon: 'add',
				children: [
					{
						id: 'inner',
						label: 'Inner',
						icon: 'add',
						children: [{ id: 'one', label: 'One', icon: 'add', singleOnly: true, run: NOTHING }]
					},
					{ id: 'kept', label: 'Kept', icon: 'add', run: NOTHING }
				]
			}
		];
		const shape = barShape(deep);
		expect(shape.rest[0].children?.map((verb) => verb.id)).toEqual(['kept']);
	});
});

describe("the file menu's parts", () => {
	const ids = (groups: Verb[][]) => groups.map((group) => group.map((verb) => verb.id));

	it('draws the file menu in its groups, alphabetical inside each, Delete last and alone', () => {
		expect(ids(menuGroups(verbsFor()))).toEqual([
			['add', 'pin', 'rate'],
			['link', 'save'],
			['compress', 'move', 'rename'],
			['auto-enrich', 'enrich'],
			['hide', 'share'],
			['delete']
		]);
	});

	it('keeps the three enrich rows together, in their sequence rather than the alphabet', () => {
		const groups = menuGroups(verbsFor({ handlers: { ...HANDLERS, keepLocal: NOTHING } }));
		expect(ids(groups)).toContainEqual(['auto-enrich', 'enrich', 'keep-local']);
	});

	it('comes in the same parts, in the same order, as a wall of people', () => {
		const partsOf = (groups: Verb[][]) =>
			groups.map((group) => (group[0].destructive ? 'danger' : (group[0].group ?? 'none')));
		const wall = partsOf(
			menuGroups(
				entityVerbs({
					isAdmin: true,
					handlers: {
						rename: NOTHING,
						tag: PICK,
						favorite: NOTHING,
						rate: NOTHING,
						share: NOTHING,
						hide: NOTHING,
						merge: NOTHING,
						remove: NOTHING
					}
				})
			)
		);
		const file = partsOf(menuGroups(verbsFor()));
		const order = [...VERB_GROUPS.map((one) => one.group as string), 'danger'];
		for (const parts of [wall, file]) {
			expect(parts.map((part) => order.indexOf(part))).toEqual(
				[...parts.map((part) => order.indexOf(part))].sort((a, b) => a - b)
			);
		}
		expect(wall[0]).toBe(file[0]);
		expect(wall.at(-1)).toBe('danger');
	});
});

describe('Copy image for somebody who may not save', () => {
	const COPYING = {
		label: () => 'Copy image',
		icon: () => 'content_copy' as const
	};
	const still = { media_type: 'image', favorite: false, concealed: false };

	function offered(isAdmin: boolean, canSave: boolean): string[] {
		return fileVerbs(
			{
				isAdmin,
				canSave,
				showingHidden: false,
				count: 1,
				subject: still,
				handlers: HANDLERS
			},
			COPYING
		)
			.filter((verb) => verb.id === 'save')
			.map((verb) => verb.label);
	}

	it('is not offered to a guest while saving is turned off', () => {
		expect(offered(false, false)).toEqual([]);
	});

	it('is offered to an admin, and to a guest with saving turned on', () => {
		expect(offered(true, true)).toEqual(['Copy image']);
		expect(offered(false, true)).toEqual(['Copy image']);
	});

	it("is fed from the session's own answer in the shared file menu", () => {
		const menu = readFileSync('src/lib/components/common/FileVerbs.svelte', 'utf8');
		expect(menu).toMatch(/canSave: session\.canSave,/);
	});
});

describe("Open in Theater on one file's own menu", () => {
	const OPENING: FileVerbHandlers = { ...HANDLERS, play: NOTHING, theater: NOTHING };
	const CLIP = { media_type: 'video', favorite: false, concealed: false };
	const ids = (context: Partial<Parameters<typeof fileVerbs>[0]>) =>
		fileVerbs(
			{
				isAdmin: false,
				canSave: false,
				showingHidden: false,
				count: 1,
				subject: CLIP,
				handlers: OPENING,
				...context
			},
			SAVING
		).map((verb) => verb.id);

	it('is offered on a video, for a guest as for an admin, with no Play beside it', () => {
		expect(ids({})).toContain('theater');
		expect(ids({ isAdmin: true })).toContain('theater');
		expect(ids({})).not.toContain('play');
	});

	it('is offered on a picture, and not on a locked tile or where the page opens no Theater', () => {
		expect(ids({ subject: { ...CLIP, media_type: 'image' } })).toContain('theater');
		expect(ids({ subject: { ...CLIP, concealed: true } })).not.toContain('theater');
		expect(ids({ allLocked: true })).not.toContain('theater');
		expect(ids({ handlers: { ...HANDLERS, play: NOTHING } })).not.toContain('theater');
	});

	it('leaves a guest the pin wherever the wall pins, as it leaves an admin', () => {
		expect(ids({})).toContain('pin');
		expect(ids({ isAdmin: true })).toContain('pin');
	});
});

describe('Play over picked files', () => {
	const PLAYING: FileVerbHandlers = { ...HANDLERS, play: NOTHING };
	const ids = (context: Partial<Parameters<typeof fileVerbs>[0]>) =>
		fileVerbs(
			{
				isAdmin: false,
				canSave: false,
				showingHidden: false,
				count: 2,
				handlers: PLAYING,
				...context
			},
			SAVING
		).map((verb) => verb.id);
	const ONE = { media_type: 'video', favorite: false, concealed: false };

	it('is offered over several, for a guest as for an admin, first in the open group', () => {
		expect(ids({})).toContain('play');
		expect(ids({ isAdmin: true })).toContain('play');
		const play = fileVerbs(
			{ isAdmin: false, canSave: false, showingHidden: false, count: 2, handlers: PLAYING },
			SAVING
		).find((verb) => verb.id === 'play');
		expect(play).toMatchObject({ label: 'Play', icon: 'play_arrow', group: 'open', primary: true });
	});

	it("is on the bar for one pick, never on one file's own menu, where a press opens it", () => {
		expect(ids({ count: 1, subject: null })).toContain('play');
		expect(ids({ count: 1, subject: ONE })).not.toContain('play');
		expect(ids({ count: 2, subject: ONE })).toContain('play');
	});

	it('is not offered over locked tiles, nothing picked, or where nothing can play', () => {
		expect(ids({ allLocked: true })).not.toContain('play');
		expect(ids({ count: 0 })).not.toContain('play');
		expect(
			fileVerbs(
				{ isAdmin: true, canSave: false, showingHidden: false, count: 2, handlers: HANDLERS },
				SAVING
			).map((verb) => verb.id)
		).not.toContain('play');
	});
});
