// SPDX-License-Identifier: AGPL-3.0-or-later
/* What was asked about one recap that is answered once another is open: the open one keeps its own
 * lists, its own cards and its own sheets. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const mocks = vi.hoisted(() => ({
	at: null as unknown as { params: { id: string } },
	kept: vi.fn()
}));

vi.mock('$app/navigation', () => ({ goto: vi.fn(), replaceState: vi.fn() }));
vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	const at = reactiveProps<{ params: { id: string } }>({ params: { id: 'r1' } });
	mocks.at = at;
	return {
		navigating: { to: null },
		page: {
			state: {},
			url: new URL('http://sift.local/insights/recaps/r1'),
			get params() {
				return at.params;
			}
		}
	};
});
vi.mock('$lib/shell/session.svelte', () => ({ session: { isAdmin: true } }));
vi.mock('$lib/components/insights/cards/kinds', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/components/insights/cards/kinds')>()),
	keepAsCollections: mocks.kept
}));

await import('$app/state');
const { api, ApiError } = await import('$lib/api/client');
const { words } = await import('$lib/design/testing.svelte');
const Page = (await import('./+page.svelte')).default;

interface Out {
	at: string;
	land: (answer: unknown) => void;
	refuse: (why: Error) => void;
}

const said = (text: string, over: Record<string, unknown> = {}) => [
	{ text, kind: null, id: null, href: null, gone: false, rest: [], lead: '', ...over }
];
const card = (kind: string, statement: unknown[]) => ({
	id: kind,
	kind,
	statement,
	figure: null,
	cover: null,
	rows: [],
	chart: null,
	calendar: null,
	figures: [],
	hidden_things: [],
	hidden: false
});
const recap = (id: string, year: string, kinds: string[]) => ({
	id,
	period: `year:${year}`,
	title: `Your ${year}`,
	span: year,
	heading: `${year}, in cards`,
	made_at: 1,
	hidden_line: null,
	first_day: `${year}-01-01`,
	cards: kinds.map((kind) => card(kind, said('Elina Sorrel', { kind: 'person', id: `p-${id}` })))
});
const lists = (year: string) => ({
	lists: [
		{
			key: 'most_viewed',
			name: `Your ${year}, most viewed`,
			asset_ids: ['a1'],
			ticked: true,
			kept: null
		}
	]
});
const steps = (page: string) => ({ steps: [{ piece: said(page)[0], after_ms: 0 }], more: 0 });

let answers: Record<string, unknown>;
let out: Out[];
let holding: RegExp | null;
let drawn: ReturnType<typeof mount> | undefined;

function waiting(at: string): Promise<unknown> {
	return new Promise((land: (answer: unknown) => void, refuse: (why: Error) => void) => {
		out.push({ at, land, refuse });
	});
}

beforeEach(() => {
	out = [];
	holding = null;
	mocks.kept.mockReset();
	mocks.at.params = { id: 'r1' };
	answers = {
		'/insights/recaps/r1': recap('r1', '2024', ['closing', 'o']),
		'/insights/recaps/r2': recap('r2', '2025', ['closing', 'o']),
		'/insights/recaps/r1/keep': lists('2024'),
		'/insights/recaps/r2/keep': lists('2025')
	};
	vi.spyOn(api, 'get').mockImplementation(((path: string) => {
		if (holding?.test(path)) return waiting(path);
		if (path in answers) return Promise.resolve(structuredClone(answers[path]));
		return Promise.reject(new ApiError(404, 'Not found.'));
	}) as never);
	vi.spyOn(api, 'put').mockImplementation(((path: string) => waiting(path)) as never);
	vi.spyOn(api, 'post').mockResolvedValue(undefined as never);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 12; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function open(): Promise<void> {
	drawn = mount(Page, { target: document.body });
	await settle();
}

async function go(id: string): Promise<void> {
	mocks.at.params = { id };
	await settle();
}

async function press(named: string): Promise<void> {
	const found = [...document.querySelectorAll('button')].filter((one) => words(one) === named);
	if (found.length === 0) throw new Error(`no button "${named}": ${words(document.body)}`);
	found.at(-1)!.click();
	await settle();
}

const screen = () => words(document.body);
const dialog = () => words(document.querySelector('[role="dialog"]'));

it('does not open the lists of the recap just left over the one open now', async () => {
	await open();
	holding = /r1\/keep$/;
	await press('Keep as Collections');
	await go('r2');
	expect(screen()).toContain('2025, in cards');
	out[0].land(lists('2024'));
	await settle();
	expect(document.querySelector('[role="dialog"]')).toBeNull();
});

it('shuts an open sheet with the recap it is about', async () => {
	await open();
	await press('Keep as Collections');
	expect(dialog()).toContain('Your 2024, most viewed');
	await go('r2');
	await vi.waitFor(() => expect(document.querySelector('[role="dialog"]')).toBeNull());
	await go('r1');
	await press('Remove from recap');
	expect(dialog()).toContain('Elina Sorrel');
	await go('r2');
	await vi.waitFor(() => expect(document.querySelector('[role="dialog"]')).toBeNull());
});

it("keeps the open recap's lists up when the last one's are kept", async () => {
	let done: (kept: unknown[]) => void = () => {};
	mocks.kept.mockReturnValue(new Promise((land: (kept: unknown[]) => void) => (done = land)));
	await open();
	await press('Keep as Collections');
	await press('Keep');
	await go('r2');
	await press('Keep as Collections');
	expect(dialog()).toContain('Your 2025, most viewed');
	done([]);
	await settle();
	expect(dialog()).toContain('Your 2025, most viewed');
});

it("draws the open recap's own session, not the last one's", async () => {
	answers['/insights/recaps/r1'] = recap('r1', '2024', ['session']);
	answers['/insights/recaps/r2'] = recap('r2', '2025', ['session']);
	answers['/insights/recaps/r2/session'] = steps('Theater');
	holding = /r1\/session$/;
	await open();
	await go('r2');
	expect(screen()).toContain('Theater');
	out[0].land(steps('Browse'));
	await settle();
	expect(screen()).toContain('Theater');
	expect(screen()).not.toContain('Browse');
});

it('goes on saying a recap is not there when the last one is read through', async () => {
	answers['/insights/recaps/r1'] = recap('r1', '2024', ['session']);
	delete answers['/insights/recaps/r2'];
	holding = /r1\/session$/;
	await open();
	await go('r2');
	const missing = screen();
	out[0].land(steps('Browse'));
	await settle();
	expect(screen()).toBe(missing);
});

it('leaves out of the open recap only what was ticked in it', async () => {
	await open();
	await press('Remove from recap');
	document.querySelector<HTMLElement>('[role="dialog"] [role="checkbox"]')!.click();
	await settle();
	await press('Save');
	await go('r2');
	await press('Remove from recap');
	out[0].land(undefined);
	await settle();
	expect(dialog()).toContain('Elina Sorrel');
	document.querySelector<HTMLElement>('[role="dialog"] [role="checkbox"]')!.click();
	await settle();
	await press('Save');
	expect(vi.mocked(api.put).mock.calls.at(-1)).toEqual([
		'/insights/recaps/r2/left-out',
		{ body: { ids: ['p-r2'] } }
	]);
});

it('starts the next recap with every picture ticked', async () => {
	await open();
	const boxes = () =>
		[...document.querySelectorAll<HTMLElement>('[role="checkbox"]')].filter(
			(one) => !one.closest('[role="dialog"]')
		);
	const ticked = () => boxes().map((one) => one.getAttribute('aria-checked'));
	const first = ticked();
	const at = first.indexOf('true');
	boxes()[at].click();
	await settle();
	expect(ticked()).not.toEqual(first);
	await go('r2');
	expect(ticked()).toEqual(first);
});
