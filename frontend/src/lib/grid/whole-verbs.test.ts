/* Which verbs take everything a wall matches: every one the bar offers has its line, none runs on
 * the first files silently, and one under its limit is handed the ids. */
import { describe, expect, it, vi } from 'vitest';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { barShape, flatVerbs, type Verb, type VerbPick } from '$lib/components/common/verbs';
import type { Everything } from '$lib/library/kept-selection.svelte';
import { fileVerbs, type FileVerbHandlers } from './verbs';
import { overEverything, TAKES } from './whole-verbs';

const ran = vi.fn();
const LIST: VerbPick = {
	kind: 'tag',
	plural: 'tags',
	ask: async () => ({ choices: [], more: 0 }),
	pick: async (ids) => (ran(ids), 'landed'),
	unpick: async () => 'landed',
	already: async () => ({})
};
const handlers = new Proxy({} as FileVerbHandlers, {
	get: (_all, name) =>
		['tag', 'collect', 'assign', 'site', 'photoSet', 'song'].includes(String(name)) ? LIST : ran
});

function offered(isAdmin: boolean): Verb[] {
	const box = { word: 'fen', name: 'Fen' };
	return fileVerbs(
		{
			isAdmin,
			canSave: true,
			showingHidden: false,
			someHidden: true,
			count: 312_027,
			canMove: true,
			canCompress: true,
			enrichBoxes: [box],
			songLookup: box,
			runGroups: [
				{
					family: 'scan',
					label: 'Scan',
					every: { key: 'scan', label: 'Everything' },
					passes: [{ key: 'probe', label: 'Read' }]
				}
			] as never,
			handlers
		},
		{ label: () => 'Save', icon: () => 'download' }
	);
}

const whole = (count: number, state = 'ready') => ({ count, kept: { state } }) as Everything;
const byId = async () => ['a1', 'a2'];
/** The rows of the bar, a door's own among them. */
const rows = (verbs: readonly Verb[]): Verb[] =>
	verbs.flatMap((verb) => [verb, ...rows(verb.children ?? [])]);

describe('the table', () => {
	it.each([true, false])('has a line for every verb the bar offers (an admin: %s)', (isAdmin) => {
		const shape = barShape(offered(isAdmin), Number.POSITIVE_INFINITY, true);
		const all = [...shape.named.flatMap((one) => [one, ...(one.ways ?? [])]), ...shape.rest];
		if (shape.door) all.push(shape.door, ...(shape.door.children ?? []));
		expect(all.map((verb) => verb.id).filter((id) => !(id in TAKES))).toEqual([]);
	});

	it('has none for a verb that is gone', () => {
		const ids = new Set([...rows(offered(true)), ...rows(offered(false))].map((one) => one.id));
		expect(Object.keys(TAKES).filter((id) => !ids.has(id))).toEqual([]);
	});
});

describe('over more than a verb takes', () => {
	const over = overEverything(offered(true), whole(312_027), byId);
	const named = (id: string) => rows(over).find((verb) => verb.id === id);

	it('greys it with how many it takes, its list and its rows gone with it', () => {
		for (const [id, takes] of Object.entries(TAKES)) {
			const verb = named(id);
			if (verb === undefined) continue;
			expect(verb.disabled ?? false, id).toBe(takes !== 'everything');
			if (takes === 'everything') continue;
			expect(verb.why).toBe(`Select ${takes.most.toLocaleString()} files or fewer to ${takes.to}.`);
			expect(verb.children ?? verb.pick).toBeUndefined();
		}
	});

	it('puts it behind the dots on a phone, where its row says why', () => {
		phoneWidth.yes = true;
		const shape = barShape(overEverything(offered(true), whole(312_027), byId));
		phoneWidth.yes = false;
		expect(shape.named.map((verb) => verb.id)).toEqual(['add', 'delete']);
		expect(shape.rest.find((verb) => verb.id === 'play')?.why).toContain('1,000 files or fewer');
	});

	it('holds a verb the table has no line for to a selection by id', () => {
		const [odd] = overEverything([{ id: 'odd', label: 'Odd', icon: 'add' }], whole(1001), byId);
		expect(odd.why).toBe('Select 1,000 files or fewer to do this.');
	});

	it('leaves a verb about one file as it was', () => {
		expect(flatVerbs(over).find((verb) => verb.id === 'link')?.disabled).toBeUndefined();
	});
});

it('waits, every verb of it, while the files are listed', () => {
	const over = overEverything(offered(true), whole(312_027, 'listing'), byId);
	for (const verb of over.filter((one) => !one.singleOnly)) {
		expect(verb.disabled, verb.id).toBe(true);
		expect(verb.why).toContain('Sift is still loading these files');
	}
	expect(barShape(over, Number.POSITIVE_INFINITY, true).door).toBeNull();
});

describe('under what a verb takes', () => {
	const under = overEverything(offered(true), whole(400), byId);
	const named = (id: string) => rows(under).find((verb) => verb.id === id)!;

	it('reads the files by id and hands them over', async () => {
		for (const id of ['compress', 'share', 'run-now:scan:probe']) {
			ran.mockClear();
			named(id).run!([]);
			await vi.waitFor(() => expect(ran).toHaveBeenCalled());
			expect(ran.mock.calls[0][0], id).toEqual(['a1', 'a2']);
		}
	});

	it('puts them on what is picked from a list, which wears no tick it cannot know', async () => {
		ran.mockClear();
		const list = named('assign').pick!;
		expect(list.already ?? list.unpick).toBeUndefined();
		expect(await list.pick([], { id: 'p', name: 'Ada' })).toBe('landed');
		expect(ran).toHaveBeenCalledWith(['a1', 'a2']);
	});

	it('does nothing where the files could not be read', async () => {
		ran.mockClear();
		const none = overEverything(offered(true), whole(400), async () => null);
		const list = rows(none).find((verb) => verb.id === 'site')!.pick!;
		expect(await list.pick([], { id: 's', name: 'Fen' })).toBe('refused');
		expect(ran).not.toHaveBeenCalled();
	});
});
