// SPDX-License-Identifier: AGPL-3.0-or-later
/* One group of faces left for another: what was asked or decided about the first is not drawn on,
 * asked of, or walked away from the second. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	at: null as unknown as { params: { id: string } },
	left: [] as string[],
	show: vi.fn(),
	again: [] as (() => void)[]
}));

vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	const at = reactiveProps<{ params: { id: string } }>({ params: { id: 'one' } });
	mocks.at = at;
	return {
		navigating: { to: null },
		page: {
			state: {},
			url: new URL('http://localhost/organize/faces-to-name/one'),
			get params() {
				return at.params;
			}
		}
	};
});
vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: () => {}, pushState: () => {} }));
vi.mock('$lib/library/changes.svelte', async (importActual) => ({
	...(await importActual<typeof import('$lib/library/changes.svelte')>()),
	reloadOnLibraryChange: (read: () => void) => void mocks.again.push(read)
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/shell/navigation.svelte', async (importActual) => ({
	...(await importActual<typeof import('$lib/shell/navigation.svelte')>()),
	leaveFor: async (href: string) => void mocks.left.push(href)
}));

await import('$app/state');
const { api } = await import('$lib/api/client');
const { words } = await import('$lib/design/testing.svelte');
const PileDetail = (await import('./PileDetail.svelte')).default;

interface Out {
	at: string;
	land: (answer: unknown) => void;
}

const OFFERS = '/faces/fingerprints/offers';
const offer = (pile: string, name: string) => ({
	pile_id: pile,
	entry_id: `e-${pile}`,
	name,
	source: '',
	faces: 0,
	confirmed: 0
});

let status: string;
let sizes: Record<string, number>;
let offers: unknown[];
let holding: RegExp | null;
let out: Out[];
let drawn: ReturnType<typeof mount> | undefined;

function waiting(at: string): Promise<unknown> {
	return new Promise((land: (answer: unknown) => void) => {
		out.push({ at, land });
	});
}

beforeEach(() => {
	status = 'open';
	sizes = { one: 2, two: 2 };
	offers = [];
	holding = null;
	out = [];
	mocks.left.length = 0;
	mocks.again.length = 0;
	mocks.show.mockReset();
	mocks.at.params = { id: 'one' };
	vi.spyOn(api, 'get').mockImplementation(((path: string) => {
		if (holding?.test(path)) return waiting(path);
		if (path === '/workbench') return Promise.resolve({ queues: [] });
		if (path === OFFERS) return Promise.resolve({ items: offers });
		const id = /^\/faces\/groups\/(one|two)$/.exec(path)?.[1];
		if (!id) return Promise.resolve({});
		const faces = Array.from({ length: sizes[id] }, (_: unknown, n: number) => ({
			track_id: `${id}-${n}`,
			asset_id: `a-${id}-${n}`,
			started_ms: 0,
			ended_ms: 3000,
			picture_ms: 1200
		}));
		return Promise.resolve({
			group: { id, status, size: faces.length, faces },
			total: faces.length,
			offset: 0
		});
	}) as never);
	vi.spyOn(api, 'post').mockImplementation(((path: string) => waiting(path)) as never);
	vi.spyOn(api, 'del').mockImplementation(((path: string) => waiting(path)) as never);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 25; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	await new Promise((done: (value: unknown) => void) => setTimeout(done, 0));
	flushSync();
}

const tiles = () =>
	[...document.querySelectorAll('[data-tile-id]')].map((one) => one.getAttribute('data-tile-id'));
const said = () => words(document.body);

async function open(): Promise<void> {
	drawn = mount(PileDetail, { target: document.body });
	await vi.waitFor(async () => {
		await settle();
		expect(tiles()).toContain('one-0');
	});
}

async function go(id: string): Promise<void> {
	mocks.at.params = { id };
	await settle();
}

async function press(named: string): Promise<void> {
	const found = [
		...document.querySelectorAll<HTMLButtonElement>('button, [role="menuitem"]')
	].filter((one) => words(one) === named);
	if (found.length === 0) throw new Error(`no button "${named}": ${said()}`);
	found.at(-1)!.click();
	await settle();
}

async function pick(id: string): Promise<void> {
	document
		.querySelector(`[data-tile-id="${id}"]`)!
		.dispatchEvent(new MouseEvent('click', { bubbles: true, cancelable: true, ctrlKey: true }));
	await settle();
}

it('does not ask about the last group while the offers are read again', async () => {
	offers = [offer('one', 'Elina Sorrel')];
	await open();
	expect(said()).toContain('This group looks like Elina Sorrel');
	holding = /offers$/;
	await go('two');
	expect(said()).not.toContain('Elina Sorrel');
});

it('keeps the newest answer about who a group looks like', async () => {
	await open();
	holding = /offers$/;
	mocks.again[0]();
	mocks.again[0]();
	await settle();
	out[1].land({ items: [] });
	await settle();
	out[0].land({ items: [offer('one', 'Elina Sorrel')] });
	await settle();
	expect(said()).not.toContain('Elina Sorrel');
});

it('does not say the open group is the person made from the last one', async () => {
	offers = [offer('one', 'Elina Sorrel')];
	await open();
	await press('Create a person');
	await go('two');
	out[0].land({ person_id: 'p1' });
	await settle();
	expect(mocks.show).toHaveBeenCalled();
	expect(said()).not.toContain('is now in People');
});

it('keeps what is picked in the open group, and stays, when the last one is decided', async () => {
	await open();
	await pick('one-0');
	await press('Delete');
	await press('Delete permanently');
	expect(out).toHaveLength(1);
	sizes.two = 1;
	await go('two');
	await pick('two-0');
	const before = said();
	sizes.two = 0;
	out[0].land({ changed: 1, skipped: 0 });
	await settle();
	expect(said()).toBe(before);
	expect(mocks.left).toEqual([]);
	expect(mocks.show).toHaveBeenCalledWith('That face has been deleted', { tone: 'success' });
});

it('stays on the open group when the last one is restored', async () => {
	status = 'ignored';
	await open();
	await press('Restore');
	await go('two');
	const restore = [...document.querySelectorAll('button')].find((one) => words(one) === 'Restore');
	expect(restore?.disabled).toBe(false);
	out[0].land({});
	await settle();
	expect(mocks.left).toEqual([]);
});

it('stays where it is when a group is restored or emptied after the page is left', async () => {
	const { wordsOf } = await import('$lib/components/common/toast-pieces');
	status = 'ignored';
	await open();
	await press('Restore');
	unmount(drawn!);
	drawn = undefined;
	out[0].land({});
	await settle();
	expect(mocks.left).toEqual([]);
	expect(mocks.show.mock.calls.map(([words]) => wordsOf(words))).toEqual([
		'The group of 2 faces is restored'
	]);

	status = 'open';
	await open();
	await pick('one-0');
	await press('Delete');
	await press('Delete permanently');
	unmount(drawn!);
	drawn = undefined;
	sizes.one = 0;
	out[1].land({ changed: 1, skipped: 0 });
	await settle();
	expect(mocks.left).toEqual([]);
	expect(mocks.show).toHaveBeenLastCalledWith('That face has been deleted', { tone: 'success' });
});

it('stays where it is when the page is left while an emptied group is read again', async () => {
	await open();
	await pick('one-0');
	await press('Delete');
	await press('Delete permanently');
	holding = /groups\/one$/;
	out[0].land({ changed: 2, skipped: 0 });
	await settle();
	const read = out.at(-1)!;
	expect(read.at).toBe('/faces/groups/one');
	unmount(drawn!);
	drawn = undefined;
	read.land({ group: { id: 'one', status, size: 0, faces: [] }, total: 0, offset: 0 });
	await settle();
	expect(mocks.left).toEqual([]);
});

it("does not raise the last group's faces on the open one, once they are all read", async () => {
	await open();
	holding = /tracks$/;
	document
		.querySelector('button[aria-label="More choices for these faces"]')!
		.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	await settle();
	const row = (named: string) =>
		[...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find((one) =>
			words(one).includes(named)
		);
	const naming = row('Add as person')!;
	naming.focus();
	naming.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowRight', bubbles: true }));
	await vi.waitFor(() => expect(row('All 2 in this group')).toBeDefined());
	row('All 2 in this group')!.click();
	await settle();
	expect(out).toHaveLength(1);
	await go('two');
	out[0].land({ track_ids: ['one-0', 'one-1'] });
	await settle();
	expect(said()).not.toContain('selected');
});

it('takes the bar down with the group it was raised over', async () => {
	await open();
	await press('Add as person');
	expect(said()).toContain('2 faces selected');
	await go('two');
	expect(said()).not.toContain('selected');
});

it('draws no face of the last group while the next is read', async () => {
	await open();
	holding = /groups\/two$/;
	await go('two');
	expect(tiles()).toEqual([]);
});

it('does not read how well everybody is known until a picker asks', async () => {
	await open();
	expect(vi.mocked(api.get).mock.calls.map((call) => call[0])).not.toContain(
		'/faces/references/strength'
	);
});
