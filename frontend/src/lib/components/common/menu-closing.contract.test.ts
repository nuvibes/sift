/*
 * A menu that has done what it was opened for closes, the whole chain of it, and the selection it
 * acted on lets go; a multi-pick keeps both until its menu closes; a refused pick keeps the
 * selection for another try.
 *
 * Two halves. Read from the source: the only rows that may hold a menu open after a press are the
 * declared ones, and every menu root that draws a caller's rows tells them when it closes, so a new
 * row or a new root is covered or fails here. Mounted for real: a list drawn through `RowMenu` (the
 * selection bar's door) answers `finished` once, after the menu closed and a pick landed, and
 * never for a refusal. Timers are faked, as in `PickMenu.svelte.test.ts`, which says why.
 */
import { readFileSync, readdirSync, statSync } from 'node:fs';
import { dirname, join, relative, resolve } from 'node:path';
import { fileURLToPath } from 'node:url';

import { flushSync, mount, unmount } from 'svelte';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

import RowMenu from './RowMenu.svelte';
import { api } from '$lib/api/client';
import { forgetUse } from '$lib/search/frequent.svelte';
import type { PickChoice, PickLanded, Verb } from './verbs';

/* What the reads answer, by path: the lookups the file host asks before its rows can be drawn. */
const GETS = vi.hoisted((): Record<string, unknown> => ({
	'/stash-boxes': { boxes: [] },
	'/music/lookup': { source: 'songs', label: 'Songs', ready: true },
	'/importing/run-now': {
		groups: [
			{
				family: 'scan',
				label: 'Scan',
				every: { key: 'scan', label: 'Every pass' },
				passes: [{ key: 'hash', label: 'Fingerprint' }]
			}
		]
	}
}));

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async (path: string) => GETS[path] ?? { items: [] }),
		post: vi.fn(),
		put: vi.fn(async () => undefined),
		del: vi.fn()
	},
	ApiError: class extends Error {}
}));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: vi.fn() } }));

const SOURCE = resolve(dirname(fileURLToPath(import.meta.url)), '..', '..', '..');

function everySvelteFile(dir: string): string[] {
	const found: string[] = [];
	for (const entry of readdirSync(dir)) {
		const path = join(dir, entry);
		if (statSync(path).isDirectory()) found.push(...everySvelteFile(path));
		else if (entry.endsWith('.svelte') && !entry.includes('.test.')) found.push(path);
	}
	return found;
}

const FILES = everySvelteFile(SOURCE).map((path) => ({
	name: relative(SOURCE, path).replaceAll('\\', '/'),
	text: readFileSync(path, 'utf8')
}));

/*
 * The rows that stay open after a press, each with why. A row of the library closes its menu on
 * select unless its handler refuses the select (`preventDefault` in `onSelect`) or says
 * `closeOnSelect={false}`, and a press the library never sees (a right press, a Shift press)
 * cannot close it either.
 */
const STAYS_OPEN: Record<string, string> = {
	'lib/components/common/ContextMenuItem.svelte':
		'a switch row: its tick is the state, and the menu stays to flip it back (DESIGN 9.8)',
	'lib/components/common/PickMenu.svelte':
		'the multi-pick: a right press or Shift and a left press acts and stays for the next pick; a plain press acts and closes'
};

/** Whether a file holds a menu open after a press, by any of the three ways above. */
function holdsOpen(text: string): boolean {
	const refusesSelect = [...text.matchAll(/onSelect=\{/g)].some((at) =>
		text.slice(at.index, at.index + 240).includes('preventDefault')
	);
	const staysOnContextMenu = /oncontextmenu=\{[^}]*(?:pickAndStay|stay)/i.test(text);
	return refusesSelect || staysOnContextMenu || /closeOnSelect=\{?\s*false/.test(text);
}

/* The menu roots that draw rows a caller hands them, and so must say when they close. */
const ROOTS = /<(?:ContextMenu|DropdownMenu)\.Root\b/;
const OWN_ROWS: Record<string, string> = {
	'lib/components/common/NumberInput.svelte':
		'its unit chooser draws its own fixed rows and offers no act on a selection'
};

describe('which menus stay open after a press', () => {
	it('is only the declared rows, so a new one is decided here rather than by accident', () => {
		const holding = FILES.filter((file) => holdsOpen(file.text)).map((file) => file.name);
		expect(holding.sort()).toEqual(Object.keys(STAYS_OPEN).sort());
	});

	it('the multi-pick says how to pick more than one, and a plain press still closes', () => {
		const pick = FILES.find((file) => file.name.endsWith('common/PickMenu.svelte'))?.text ?? '';
		expect(pick).toContain('Right-click or Shift+click to select more than one');
		// The plain press is the library's select, left to close the menu.
		expect(pick).toMatch(/onSelect=\{\(\) => choose\(choice\)\}/);
	});

	it('every menu root that draws a caller rows tells them when the whole menu closes', () => {
		const roots = FILES.filter((file) => ROOTS.test(file.text)).map((file) => file.name);
		expect(roots.length).toBeGreaterThan(1);
		for (const name of roots) {
			if (name in OWN_ROWS) continue;
			const text = FILES.find((file) => file.name === name)?.text ?? '';
			expect(text, `${name} hands its rows whenClosed`).toMatch(
				/whenClosed:\s*closings\.whenClosed/
			);
			expect(text, `${name} runs them as it closes`).toMatch(/if \(!next\) closings\.closed\(\)/);
		}
	});
});

/* --- mounted: the bar's door, the list in it, and what `finished` is told ------------------- */

const ROWS = [
	{ id: 'c-amber', name: 'Amber' },
	{ id: 'c-dune', name: 'Dune' }
];

let instance: ReturnType<typeof mount> | null = null;

function takeDown(): void {
	if (instance) unmount(instance);
	instance = null;
	document.body.innerHTML = '';
}

beforeEach(() => {
	vi.useFakeTimers();
	forgetUse('collection');
});

afterEach(() => {
	takeDown();
	vi.useRealTimers();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) await Promise.resolve();
	flushSync();
}

/** The bar's door with one list in it, opened onto the list. */
async function openList(landed: PickLanded, finished: () => void): Promise<void> {
	takeDown();
	const verbs: Verb[] = [
		{
			id: 'collect',
			label: 'Collection',
			icon: 'box',
			pick: {
				kind: 'collection',
				plural: 'collections',
				ask: async () => ({ choices: ROWS, more: 0 }),
				pick: async (_ids: string[], _choice: PickChoice) => landed,
				finished
			}
		}
	];
	const host = document.createElement('div');
	document.body.appendChild(host);
	instance = mount(RowMenu, { target: host, props: { verbs, ids: ['f1', 'f2'], label: 'More' } });
	flushSync();
	host.querySelector('button')?.click();
	flushSync();
	const door = [...document.querySelectorAll('[role="menuitem"]')].find((row) =>
		(row.textContent ?? '').includes('Collection')
	);
	(door as HTMLElement).click();
	flushSync();
	await settle();
}

function row(words: string): HTMLElement {
	const found = [...document.querySelectorAll('.pick [role="menuitem"]')].find((one) =>
		(one.textContent ?? '').includes(words)
	);
	if (!(found instanceof HTMLElement)) throw new Error(`no row saying ${words}`);
	return found;
}

function menuIsOpen(): boolean {
	return (
		document.querySelector('[data-dropdown-menu-trigger]')?.getAttribute('aria-expanded') === 'true'
	);
}

function rightPress(words: string): void {
	row(words).dispatchEvent(
		new MouseEvent('contextmenu', { bubbles: true, cancelable: true, button: 2 })
	);
	flushSync();
}

describe('a list in the selection bar', () => {
	it('closes the whole menu on a plain press, and then lets the selection go', async () => {
		const finished = vi.fn();
		await openList('landed', finished);
		row('Amber').click();
		flushSync();
		expect(menuIsOpen()).toBe(false);
		await settle();
		expect(finished).toHaveBeenCalledTimes(1);
	});

	it('keeps the selection when the pick was refused, for another try', async () => {
		const finished = vi.fn();
		await openList('refused', finished);
		row('Amber').click();
		flushSync();
		await settle();
		expect(menuIsOpen()).toBe(false);
		expect(finished).not.toHaveBeenCalled();
	});

	it('stays up through a multi-pick, and lets go once, when the menu closes', async () => {
		const finished = vi.fn();
		await openList('landed', finished);
		rightPress('Amber');
		rightPress('Dune');
		await settle();
		expect(menuIsOpen()).toBe(true);
		expect(finished).not.toHaveBeenCalled();
		// Closed from its door, as a press outside it closes it.
		document.querySelector<HTMLElement>('[data-dropdown-menu-trigger]')?.click();
		flushSync();
		await settle();
		expect(menuIsOpen()).toBe(false);
		expect(finished).toHaveBeenCalledTimes(1);
	});
});

/* --- the hosts: every list a selection's verbs offer lets that selection go when finished ---- */

describe('the lists a selection offers let it go', () => {
	it("every list on the file bar and the file menu clears the bar's selection", async () => {
		vi.useRealTimers();
		const { default: Probe } = await import('./FileVerbsDoorsProbe.test.svelte');
		const { Selection } = await import('./selection.svelte');
		const { flatVerbs } = await import('./verbs');
		const { session } = await import('$lib/shell/session.svelte');
		session.viewer = { role: 'admin', can_save_to_device: true } as typeof session.viewer;
		const selection = new Selection();
		const handed: { bar?: (ids: string[]) => Verb[] } = {};
		instance = mount(Probe, {
			target: document.body,
			props: {
				items: [],
				selection,
				ondoors: (doors: typeof handed) => Object.assign(handed, doors)
			}
		});
		flushSync();
		const lists = flatVerbs(handed.bar?.(['f1', 'f2']) ?? []).filter((verb) => verb.pick);
		expect(lists.length).toBeGreaterThan(4);
		for (const verb of lists) {
			selection.toggle('f1');
			expect(selection.count, verb.label).toBe(1);
			verb.pick?.finished?.();
			expect(selection.count, `${verb.label} lets the selection go`).toBe(0);
		}
	});

	it('the Tag list on a wall of entities lets its picks go and reads the wall again', async () => {
		const { WallVerbs } = await import('$lib/components/entity/wall-verbs.svelte');
		const changed = vi.fn();
		const clear = vi.fn();
		const verbs = new WallVerbs({ kind: () => 'person', rows: () => [], changed, clear });
		verbs.tagPick?.finished?.();
		expect(clear).toHaveBeenCalledTimes(1);
		expect(changed).toHaveBeenCalledTimes(1);
	});
});

/* --- acts that answer: the selection lets go when they worked and stays when they did not --- */

/*
 * Every press on the file bar, by what follows it. A new verb that is in neither list fails the
 * first test, so where it leaves the selection is decided rather than inherited.
 */
/* Auto-enrich's rows (every box, one box, the song lookup) are `enrich-...`; Run task's are `run-now:...`. */
const ANSWERS = ['enrich', 'enrich-', 'keep-local', 'keep-from-swaps', 'run-now:'];
const OTHERWISE: Record<string, string> = {
	add: 'a door; its lists let go through `lettingGo`',
	favorite: 'lets go in the shared actions once written',
	pin: 'lets go in the shared actions once written',
	hide: 'lets go in the shared actions once written',
	save: 'lets go in the shared actions once saved',
	move: 'asks where first; the move lets go',
	share: 'asks first; the sheet lets go when applied',
	compress: 'asks first; the sheet lets go when queued',
	edit: 'asks first; the sheet lets go when queued',
	gif: 'asks first; the sheet lets go when queued',
	delete: 'asks first; the delete lets go',
	play: 'plays them in turn, a view rather than an act on them',
	theater: 'hands them to the Theater and lets go, a view rather than an act on them',
	similar: 'one file: goes to the wall of files like it',
	link: 'one file: copies its address'
};

const answers = (id: string) =>
	ANSWERS.some((one) => (/[-:]$/.test(one) ? id.startsWith(one) : id === one));

async function fileBar(): Promise<{
	verbs: Verb[];
	selection: { count: number; toggle: (id: string) => void };
}> {
	vi.useRealTimers();
	const { default: Probe } = await import('./FileVerbsDoorsProbe.test.svelte');
	const { Selection } = await import('./selection.svelte');
	const { flatVerbs } = await import('./verbs');
	const { session } = await import('$lib/shell/session.svelte');
	session.viewer = { role: 'admin', can_save_to_device: true } as typeof session.viewer;
	const selection = new Selection();
	const handed: { bar?: (ids: string[]) => Verb[] } = {};
	instance = mount(Probe, {
		target: document.body,
		props: { items: [], selection, ondoors: (doors: typeof handed) => Object.assign(handed, doors) }
	});
	flushSync();
	handed.bar?.(['f1', 'f2']);
	for (let turn = 0; turn < 30; turn += 1) await Promise.resolve();
	return {
		verbs: flatVerbs(handed.bar?.(['f1', 'f2']) ?? []).filter((verb) => verb.run),
		selection
	};
}

async function pressed(verb: Verb, selection: { count: number; toggle: (id: string) => void }) {
	if (selection.count === 0) selection.toggle('f1');
	verb.run?.(['f1', 'f2']);
	for (let turn = 0; turn < 30; turn += 1) await Promise.resolve();
	return selection.count;
}

describe('an act that answers lets the selection go only when it worked', () => {
	it('every press on the file bar is accounted for', async () => {
		const { verbs } = await fileBar();
		const ids = verbs.map((verb) => verb.id);
		for (const wanted of [
			'enrich-all',
			'enrich-songs',
			'enrich',
			'keep-local',
			'keep-from-swaps'
		]) {
			expect(ids, wanted).toContain(wanted);
		}
		expect(ids.some((id) => id.startsWith('run-now:'))).toBe(true);
		for (const id of ids) expect(answers(id) || id in OTHERWISE, `${id} is decided`).toBe(true);
	});

	it('lets go when the server took it', async () => {
		vi.mocked(api.post).mockImplementation(
			async () => ({ said: 'Started', asked: 2, skipped: 0, queued: 2 }) as never
		);
		vi.mocked(api.put).mockImplementation(async () => ({ id: 'f1', kept_out_here: true }) as never);
		const { verbs, selection } = await fileBar();
		for (const verb of verbs.filter((one) => answers(one.id))) {
			expect(await pressed(verb, selection), `${verb.label} lets go`).toBe(0);
		}
	});

	it('keeps the selection when the server refused', async () => {
		vi.mocked(api.post).mockRejectedValue(new Error('refused'));
		vi.mocked(api.put).mockRejectedValue(new Error('refused'));
		const { verbs, selection } = await fileBar();
		for (const verb of verbs.filter((one) => answers(one.id))) {
			expect(await pressed(verb, selection), `${verb.label} keeps the picks`).toBe(1);
		}
	});

	it("an entity wall's Auto-enrich and Don't enrich let go on success, and only then", async () => {
		const { WallVerbs } = await import('$lib/components/entity/wall-verbs.svelte');
		const clear = vi.fn();
		const rows = [{ id: 'p1', name: 'Orla Venn', count: 1 }];
		const wall = new WallVerbs({ kind: () => 'person', rows: () => rows, changed: vi.fn(), clear });
		const handlers = wall.handlers;
		vi.mocked(api.post).mockResolvedValue({ asked: 1 } as never);
		vi.mocked(api.put).mockResolvedValue({ kept_local: true } as never);
		handlers.enrich?.(['p1']);
		handlers.keepLocal?.(['p1'], true);
		await settle();
		expect(clear).toHaveBeenCalledTimes(2);
		clear.mockClear();
		vi.mocked(api.post).mockRejectedValue(new Error('refused'));
		vi.mocked(api.put).mockRejectedValue(new Error('refused'));
		handlers.enrich?.(['p1']);
		handlers.keepLocal?.(['p1'], false);
		await settle();
		expect(clear).not.toHaveBeenCalled();
	});
});
