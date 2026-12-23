/* The sheets a wall's verbs open: each says what it is about, and sends it once confirmed. */

import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

const mocks = vi.hoisted(() => {
	const held: Record<string, Record<string, unknown>> = {};
	return {
		held,
		/** Stands in for a sheet with its own test file, keeping what it is handed. */
		sheet: (name: string) => ({
			default: (_anchor: Comment, props: Record<string, unknown>) => {
				held[name] = props;
				return {};
			}
		}),
		put: vi.fn(),
		del: vi.fn()
	};
});

vi.mock('$lib/components/HiddenDialog.svelte', () => mocks.sheet('hidden'));
vi.mock('$lib/components/ShareDialog.svelte', () => mocks.sheet('share'));
vi.mock('$lib/components/entity/MergeEntities.svelte', () => mocks.sheet('merge'));
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { put: mocks.put, del: mocks.del, get: vi.fn(), post: vi.fn() }
}));

import type { EntityKind } from '$lib/entity/related.svelte';
import EntityWallFlows from './EntityWallFlows.svelte';
import { WallVerbs, type WallRow } from './wall-verbs.svelte';

const ROWS: WallRow[] = [
	{ id: 'p1', name: 'Bryn Calloway', count: 3 },
	{ id: 'p2', name: '', count: 2 }
];

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
const changed = vi.fn();
const clear = vi.fn();

beforeEach(() => {
	for (const name of Object.keys(mocks.held)) delete mocks.held[name];
	mocks.put.mockResolvedValue({});
	mocks.del.mockResolvedValue(undefined);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function draw(kind: EntityKind = 'person'): Promise<WallVerbs> {
	const verbs = new WallVerbs({ kind: () => kind, rows: () => ROWS, changed, clear });
	drawn = mount(EntityWallFlows, { target: host, props: { verbs } });
	await settle();
	return verbs;
}

const dialog = () => document.querySelector<HTMLElement>('[role="alertdialog"]');
const confirm = () => dialog()?.querySelector<HTMLButtonElement>('.confirm');

it('renames to what is typed over the name, and offers no empty one', async () => {
	const verbs = await draw();
	expect(dialog()).toBeNull();
	verbs.askToRename(['p1']);
	await settle();

	expect(dialog()?.textContent).toContain('Rename "Bryn Calloway"?');
	const box = dialog()!.querySelector('input')!;
	expect(box.value).toBe('Bryn Calloway');
	expect(box.maxLength).toBe(120);
	const type = async (words: string) => {
		box.value = words;
		box.dispatchEvent(new Event('input', { bubbles: true }));
		await settle();
	};
	await type('  ');
	expect(confirm()?.disabled).toBe(true);
	await type('Nadia Vance');
	confirm()?.click();
	await settle();

	expect(mocks.put).toHaveBeenCalledExactlyOnceWith('/people/p1', {
		body: { name: 'Nadia Vance' }
	});
	expect(changed).toHaveBeenCalledOnce();
	expect(verbs.renameOpen).toBe(false);
});

it('asks about one thing by its name, with no list of what goes', async () => {
	const verbs = await draw();
	verbs.askToDelete(['p1']);
	await settle();
	expect(dialog()?.textContent).toContain('Delete "Bryn Calloway"?');
	expect(dialog()?.textContent).toContain(verbs.deleteConsequence);
	expect(confirm()?.textContent).toContain('Delete person');
	expect(dialog()?.querySelector('ul')).toBeNull();
});

it('lists several before deleting them, one in Hidden without its name', async () => {
	const verbs = await draw();
	verbs.askToDelete(['p1', 'p2']);
	await settle();

	expect(dialog()?.textContent).toContain('Delete 2 people?');
	const named = [...dialog()!.querySelectorAll('ul[aria-label="people"] li')];
	expect(named.map((one) => one.textContent)).toEqual(['Bryn Calloway', 'One in Hidden']);
	expect(mocks.del).not.toHaveBeenCalled();

	confirm()?.click();
	await settle();
	expect(mocks.del.mock.calls).toEqual([['/people/p1'], ['/people/p2']]);
	expect(clear).toHaveBeenCalledOnce();
});

it('opens sharing on what was picked, and lets the picks go once it is applied', async () => {
	const verbs = await draw();
	verbs.askToShare(['p1']);
	await settle();
	expect(mocks.held.share.open).toBe(true);
	expect(mocks.held.share.targets).toEqual([{ type: 'person', id: 'p1', label: 'Bryn Calloway' }]);

	(mocks.held.share.onapplied as () => void)();
	expect(clear).toHaveBeenCalledOnce();
	expect(changed).toHaveBeenCalledOnce();
});

it('opens the merge on the picks and closes it once they are one', async () => {
	const verbs = await draw();
	verbs.askToMerge(['p1', 'p2']);
	await settle();
	expect(mocks.held.merge.open).toBe(true);
	expect(mocks.held.merge.kind).toBe('person');
	expect(mocks.held.merge.people).toMatchObject([
		{ id: 'p1', name: 'Bryn Calloway', files: 3 },
		{ id: 'p2', files: 2 }
	]);

	(mocks.held.merge.onmerged as (into: string) => void)('p1');
	expect(verbs.mergeOpen).toBe(false);
	expect(clear).toHaveBeenCalledOnce();
	expect(changed).toHaveBeenCalledOnce();
});

it('has no merge sheet for a kind two of which are never one', async () => {
	await draw('tag');
	expect(mocks.held.merge).toBeUndefined();
	expect(mocks.held.share).toBeDefined();
});
