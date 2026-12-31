// SPDX-License-Identifier: AGPL-3.0-or-later
/* A person's, a Site's, a tag's, a Photo Set's, a song's and a collection's page: an answer about
 * the one just left draws nothing on, writes nothing to and never walks away from the one open. */
import {
	afterEach,
	beforeAll,
	beforeEach,
	describe,
	expect,
	it,
	vi,
	type MockInstance
} from 'vitest';
import { flushSync, mount, unmount, type Component } from 'svelte';

interface Place {
	params: { id: string };
	url: URL;
}
interface Out {
	at: string;
	body: unknown;
	land: (answer: unknown) => void;
	refuse: (why: Error) => void;
}

const mocks = vi.hoisted(() => ({
	at: null as unknown as { params: { id: string }; url: URL },
	left: [] as string[],
	linked: null as null | (() => Promise<void>),
	merged: null as null | ((into: string) => void)
}));

vi.mock('$app/state', async () => {
	const { reactiveProps } = await import('$lib/design/testing.svelte');
	const at = reactiveProps<Place>({
		params: { id: 'one' },
		url: new URL('http://localhost/people/one')
	});
	mocks.at = at;
	return {
		navigating: {
			to: null,
			from: null,
			type: null,
			complete: null,
			delta: null,
			willUnload: false
		},
		page: {
			state: {},
			get params() {
				return at.params;
			},
			get url() {
				return at.url;
			}
		}
	};
});
vi.mock('$app/navigation', () => ({
	goto: vi.fn(),
	replaceState: vi.fn(),
	pushState: vi.fn(),
	afterNavigate: vi.fn(),
	beforeNavigate: vi.fn()
}));
vi.mock('$lib/shell/navigation.svelte', async (importActual) => ({
	...(await importActual<typeof import('$lib/shell/navigation.svelte')>()),
	leaveFor: async (href: string) => void mocks.left.push(href)
}));
/* The chooser asks a stash-box; what is held here is what the page does once it has linked. */
vi.mock('$lib/components/record/LinkToStashBox.svelte', () => ({
	default: (_anchor: unknown, props: { onlinked: () => Promise<void> }) => {
		mocks.linked = props.onlinked;
	}
}));

/* The merge sheet counts what would move; what is held here is where the page goes after it. */
vi.mock('$lib/components/entity/MergeEntities.svelte', () => ({
	default: (_anchor: unknown, props: { onmerged: (into: string) => void }) => {
		mocks.merged = props.onmerged;
	}
}));

await import('$app/state');
const { goto } = await import('$app/navigation');
const { toasts } = await import('$lib/shell/toasts.svelte');
const { wordsOf } = await import('$lib/components/common/toast-pieces');
const { api } = await import('$lib/api/client');
const { session } = await import('$lib/shell/session.svelte');
const { words } = await import('$lib/design/testing.svelte');

const PAGES: Record<string, () => Promise<{ default: unknown }>> = {
	people: () => import('./people/[id]/+page.svelte'),
	sites: () => import('./sites/[id]/+page.svelte'),
	tags: () => import('./tags/[id]/+page.svelte'),
	'photo-sets': () => import('./photo-sets/[id]/+page.svelte'),
	songs: () => import('./songs/[id]/+page.svelte'),
	collections: () => import('./collections/[id]/+page.svelte')
};
const KINDS = Object.keys(PAGES);
const NAMES: Record<string, string> = { one: 'Elina Sorrel', two: 'Cassia Lynn' };
const UNDER_COVER =
	/^\/(faces\/identified\/people|swap\/people|people)\/\w+\/?(recognition|held-faces)?$/;

let kind: string;
let out: Out[];
/** The reads kept waiting; every other one is answered or never needed. */
let holding: RegExp | null;
let answers: Record<string, unknown>;
let drawn: ReturnType<typeof mount> | undefined;
let show: MockInstance<typeof toasts.show>;

/* Each record's form, down to what is changed in here. */
const FIELDS = Object.fromEntries(
	['person', 'site', 'tag', 'photo_set', 'song'].map((subject) => [
		subject,
		[
			{ key: 'name', subject, label: 'Name', kind: 'text', editable: true, shown: 'more' },
			{
				key: 'details',
				subject,
				label: 'Details',
				kind: 'paragraph',
				editable: true,
				shown: 'more'
			},
			{ key: 'tags', subject, label: 'Tags', kind: 'tags', editable: true, shown: 'more' }
		]
	])
);

const row = (id: string, over: Record<string, unknown> = {}) => ({
	id,
	name: NAMES[id],
	asset_count: 3,
	item_count: 3,
	people_count: 1,
	size_bytes: 30,
	favorite: false,
	rating: null,
	notes: null,
	artists: [],
	...over
});

function waiting(at: string, options?: { body?: unknown }): Promise<unknown> {
	return new Promise((land: (answer: unknown) => void, refuse: (why: Error) => void) => {
		out.push({ at, body: options?.body, land, refuse });
	});
}

/* The first page loads most of the client. */
beforeAll(async () => {
	for (const load of Object.values(PAGES)) await load();
}, 60_000);

beforeEach(() => {
	out = [];
	holding = null;
	answers = {};
	mocks.left.length = 0;
	mocks.linked = null;
	mocks.merged = null;
	vi.mocked(goto).mockClear();
	show = vi.spyOn(toasts, 'show');
	session.viewer = { id: 'u1', username: 'wren', role: 'admin' } as typeof session.viewer;
	vi.spyOn(api, 'get').mockImplementation(((path: string) => {
		if (holding?.test(path)) return waiting(`get ${path}`);
		if (path in answers) return Promise.resolve(structuredClone(answers[path]));
		const own = new RegExp(`^/${kind}/(one|two)$`).exec(path);
		if (own) return Promise.resolve(row(own[1]));
		if (/\/(tags|aliases|links)$/.test(path)) return Promise.resolve([]);
		if (path.startsWith('/stash-boxes/links/'))
			return Promise.resolve({ links: [], made_by: null });
		if (path === '/records/fields') return Promise.resolve({ subjects: FIELDS });
		if (path.endsWith('/notes')) return Promise.resolve({ notes: `About ${path.split('/')[2]}` });
		if (UNDER_COVER.test(path)) return Promise.reject(new Error('offline'));
		return new Promise(() => {});
	}) as never);
	for (const verb of ['put', 'post', 'del'] as const) {
		vi.spyOn(api, verb).mockImplementation(((path: string, options?: { body?: unknown }) =>
			waiting(`${verb} ${path}`, options)) as never);
	}
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	session.viewer = undefined;
	vi.restoreAllMocks();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 25; turn += 1) {
		flushSync();
		await Promise.resolve();
	}
	flushSync();
}

async function go(id: string): Promise<void> {
	mocks.at.params = { id };
	mocks.at.url = new URL(`http://localhost/${kind}/${id}`);
	await settle();
}

/** Off this page by way of the wall, and onto another of its kind: this page is taken down. */
async function leave(): Promise<void> {
	unmount(drawn!);
	drawn = undefined;
	await go('two');
}

async function open(which: string): Promise<void> {
	kind = which;
	await go('one');
	const page = (await PAGES[which]()).default as Component<Record<string, never>>;
	drawn = mount(page, { target: document.body });
	await settle();
	expect(document.body.textContent).toContain(NAMES.one);
}

async function press(named: string): Promise<void> {
	const found = [...document.querySelectorAll<HTMLElement>('button, [role="menuitem"]')].filter(
		(one) => one.getAttribute('aria-label') === named || words(one) === named
	);
	if (found.length === 0) {
		const all = [...document.querySelectorAll('button')].map((one) => words(one));
		throw new Error(`no button "${named}": ${all.join(' | ')}`);
	}
	found.at(-1)!.click();
	await settle();
}

/** The press that answers the question on screen. */
async function confirm(named: string): Promise<void> {
	const found = [...document.querySelectorAll<HTMLElement>('[role$="dialog"] button')].filter(
		(one) => words(one) === named
	);
	expect(found).toHaveLength(1);
	found[0].click();
	await settle();
}

async function type(box: HTMLInputElement | HTMLTextAreaElement, text: string): Promise<void> {
	box.value = text;
	box.dispatchEvent(new Event('input', { bubbles: true }));
	await settle();
}

/** The one request like this still out. */
function sent(like: RegExp): Out {
	const found = out.filter((one) => like.test(one.at));
	if (found.length !== 1)
		throw new Error(`${found.length} like ${like}: ${out.map((one) => one.at).join(', ')}`);
	return found[0];
}

const heart = () =>
	document
		.querySelector('[aria-label="Add to favorites"], [aria-label="Remove from favorites"]')
		?.getAttribute('aria-label');
const drawnAs = () => words(document.body);
const spoken = () => show.mock.calls.map(([said]) => wordsOf(said));

/** The two ways off a page: straight to another of its kind, which keeps the page's component, and
 *  by way of another screen, which takes it down. */
const MOVES: [string, () => Promise<void>][] = [
	['gone straight to', () => go('two')],
	['by way of the wall', leave]
];
const NOUNS: Record<string, string> = {
	people: 'Person',
	sites: 'Site',
	tags: 'Tag',
	'photo-sets': 'Photo Set',
	songs: 'Song',
	collections: 'Collection'
};

describe.each(KINDS)('%s: what was asked about the one just left', (which) => {
	it('its heart is not drawn on the one open now', async () => {
		await open(which);
		await press('Add to favorites');
		await go('two');
		sent(/^put .*favorite$/).land({ favorite: true, rating: null });
		await settle();
		expect(drawnAs()).toContain(NAMES.two);
		expect(heart()).toBe('Add to favorites');
	});

	it('its rating is not drawn on the one open now', async () => {
		await open(which);
		await press(`${NAMES.one}: not rated`);
		await press('4 stars');
		await go('two');
		sent(/^put .*rating$/).land({ favorite: false, rating: 4 });
		await settle();
		expect(drawnAs()).toContain(NAMES.two);
		expect(document.querySelector(`[aria-label="${NAMES.two}: not rated"]`)).not.toBeNull();
	});

	it.each(MOVES)(
		'its deletion does not walk away from the one open now, %s',
		async (_how, move) => {
			await open(which);
			await press('Options');
			await press('Delete');
			await confirm('Delete');
			await move();
			sent(/^del /).land(undefined);
			await settle();
			expect(mocks.left).toEqual([]);
			expect(spoken()).toEqual([
				`Deleted the ${NOUNS[which]} ${NAMES.one}. This didn't delete any files.`
			]);
		}
	);

	it.each(MOVES)('its refused deletion is said by its name, %s', async (_how, move) => {
		await open(which);
		await press('Options');
		await press('Delete');
		await confirm('Delete');
		await move();
		sent(/^del /).refuse(new Error('offline'));
		await settle();
		expect(mocks.left).toEqual([]);
		expect(spoken()).toEqual([`${NAMES.one} couldn't be deleted`]);
	});

	it('its deletion still goes back to the wall from its own page', async () => {
		await open(which);
		await press('Options');
		await press('Delete');
		await confirm('Delete');
		sent(/^del /).land(undefined);
		await settle();
		expect(mocks.left).toEqual([`/${which}`]);
	});
});

describe.each(['people', 'songs', 'collections'])('%s: hiding the one just left', (which) => {
	async function hide(): Promise<void> {
		// The Collections wall is read again before its Hide is over.
		answers['/collections'] = { items: [], total: 0 };
		await open(which);
		await press('Options');
		await press('Hide');
		await confirm('Hide');
	}

	it.each(MOVES)('does not walk away from the one open now, %s', async (_how, move) => {
		await hide();
		await move();
		sent(/vault/).land(undefined);
		await settle();
		expect(mocks.left).toEqual([]);
		expect(show).toHaveBeenCalledTimes(1);
	});

	it('still goes back to the wall from its own page', async () => {
		await hide();
		sent(/vault/).land(undefined);
		await settle();
		expect(mocks.left).toEqual([`/${which}`]);
	});
});

describe.each(['people', 'sites', 'songs'])('%s: merging the one just left', (which) => {
	async function merge(): Promise<(into: string) => void> {
		await open(which);
		await press('Options');
		await press('Merge into\u2026');
		return mocks.merged!;
	}

	it.each(MOVES)('does not open the one it was merged into, %s', async (_how, move) => {
		const landed = await merge();
		await move();
		landed('three');
		expect(goto).not.toHaveBeenCalled();
	});

	it('still opens it from its own page', async () => {
		(await merge())('three');
		expect(goto).toHaveBeenCalledWith(`/${which}/three`);
	});
});

describe.each(KINDS)('%s: the cover', (which) => {
	it('taken off the one just left is not drawn, and its Undo puts it back on that one', async () => {
		answers[`/${which}/one`] = row('one', { cover_asset_id: 'a1' });
		await open(which);
		await press('Remove the cover');
		await go('two');
		sent(/^put .*cover$/).land(row('one', { cover_asset_id: null }));
		await settle();
		expect(drawnAs()).toContain(NAMES.two);
		expect(drawnAs()).not.toContain(NAMES.one);

		out.length = 0;
		const undo = show.mock.calls.at(-1)![1] as { action: { run: () => void } };
		undo.action.run();
		await settle();
		expect(out.map((one) => one.at)).toEqual([`put /${which}/one/cover`]);
	});
});

describe('collections: what this page keeps itself', () => {
	const chips = () => [...document.querySelectorAll('.remove')].map((one) => one.ariaLabel);

	it('a tag taken off the one just left does not bring its tags here', async () => {
		answers['/collections/one/tags'] = [
			{ id: 't1', name: 'Harbor' },
			{ id: 't2', name: 'Dusk' }
		];
		answers['/collections/two/tags'] = [{ id: 't3', name: 'Dawn' }];
		await open('collections');
		expect(drawnAs()).toContain('Harbor');
		document.querySelector<HTMLElement>('.remove')!.click();
		await settle();
		await go('two');
		expect(chips()).toHaveLength(1);
		sent(/^post .*tags$/).land([{ id: 't2', name: 'Dusk' }]);
		await settle();
		expect(drawnAs()).toContain('Dawn');
		expect(drawnAs()).not.toContain('Dusk');
	});

	it('the tags read for the one just left do not land here', async () => {
		answers['/collections/two/tags'] = [{ id: 't3', name: 'Dawn' }];
		holding = /^\/collections\/one\/tags$/;
		await open('collections');
		await go('two');
		sent(/^get .*tags$/).land([{ id: 't1', name: 'Harbor' }]);
		await settle();
		expect(drawnAs()).toContain('Dawn');
		expect(drawnAs()).not.toContain('Harbor');
	});

	it('a tag put on is not undone by a slower read of the tags', async () => {
		answers['/collections/one/tags'] = [
			{ id: 't1', name: 'Harbor' },
			{ id: 't2', name: 'Dusk' }
		];
		answers['/collections/two/tags'] = answers['/collections/one/tags'];
		await open('collections');
		document.querySelector<HTMLElement>('.remove')!.click();
		await settle();
		holding = /^\/collections\/one\/tags$/;
		await go('two');
		await go('one');
		sent(/^post .*tags$/).land([{ id: 't2', name: 'Dusk' }]);
		await settle();
		sent(/^get .*tags$/).land([
			{ id: 't1', name: 'Harbor' },
			{ id: 't2', name: 'Dusk' }
		]);
		await settle();
		expect(drawnAs()).toContain('Dusk');
		expect(drawnAs()).not.toContain('Harbor');
	});

	it('the one just left does not stand over the next while it is read, or if it cannot be', async () => {
		holding = /^\/collections\/two$/;
		await open('collections');
		await go('two');
		expect(drawnAs()).not.toContain(NAMES.one);
		sent(/^get \/collections\/two$/).refuse(new Error('offline'));
		await settle();
		expect(drawnAs()).not.toContain(NAMES.one);
	});

	it('reads a collection once, not again for its own answer', async () => {
		await open('collections');
		const reads = vi.mocked(api.get).mock.calls.filter(([path]) => path === '/collections/one');
		expect(reads).toHaveLength(1);
	});
});

const SUBJECTS: Record<string, string> = { people: 'person', sites: 'site', tags: 'tag' };
const link = (box: string) => ({
	links: [{ box_id: box, box_name: box, box_slug: null, remote_id: `r-${box}`, url: null }],
	made_by: null
});

describe.each(Object.keys(SUBJECTS))('%s: the stash-box links', (which) => {
	const marks = () => document.body.innerHTML;

	it('read again for the one just left are not drawn on the one open now', async () => {
		answers[`/stash-boxes/links/${SUBJECTS[which]}/two`] = link('Northbox');
		await open(which);
		holding = /^\/stash-boxes\/links\/\w+\/one$/;
		void mocks.linked!();
		await settle();
		await go('two');
		expect(marks()).toContain('Northbox');
		sent(/links\/\w+\/one$/).land(link('Southbox'));
		await settle();
		expect(marks()).toContain('Northbox');
		expect(marks()).not.toContain('Southbox');
	});

	it('of the one just left are gone while the next are read', async () => {
		answers[`/stash-boxes/links/${SUBJECTS[which]}/one`] = link('Southbox');
		await open(which);
		expect(marks()).toContain('Southbox');
		holding = /^\/stash-boxes\/links\/\w+\/two$/;
		await go('two');
		expect(marks()).toContain(NAMES.two);
		expect(marks()).not.toContain('Southbox');
	});
});

describe.each(KINDS.filter((one) => one !== 'collections'))('%s: a record saved', (which) => {
	const form = () => document.querySelector<HTMLFormElement>('form[aria-label^="Editing "]');

	it('for the one just left leaves the open form up, and writes nothing to it', async () => {
		answers['/people/one/tags'] = [{ id: 't1', name: 'Harbor' }];
		answers['/people/two/tags'] = [{ id: 't2', name: 'Dusk' }];
		answers['/sites/one/tags'] = [{ id: 't1', name: 'Harbor' }];
		answers['/sites/two/tags'] = [{ id: 't2', name: 'Dusk' }];
		answers[`/${which}/one`] = row('one', { notes: 'Old', artists: [{ id: 'x', name: 'Old' }] });
		answers[`/${which}/two`] = row('two', { notes: 'Hers', artists: [{ id: 'y', name: 'Hers' }] });
		await open(which);
		await press('Edit');
		await type(form()!.querySelector('input')!, 'Jane Renamed');
		form()!.requestSubmit();
		await settle();
		await go('two');
		if (!form()) await press('Edit');
		const writes: string[] = [];
		// Every write of the save is answered in turn, whatever it goes on to send.
		for (let turn = 0; turn < 6; turn += 1) {
			for (const one of out.splice(0)) {
				writes.push(one.at);
				one.land(row('one', { name: NAMES.one }));
			}
			await settle();
		}
		expect(form()?.getAttribute('aria-label')).toBe(`Editing ${NAMES.two}`);
		expect(writes).toEqual([expect.stringMatching(/ \/[\w-]+\/one$/)]);
	});

	it('sends every part of it to the one it was typed for', async () => {
		answers[`/${which}/one/tags`] = [{ id: 't1', name: 'Harbor' }];
		answers[`/${which}/one`] = row('one', { notes: 'Old' });
		await open(which);
		await press('Edit');
		await type(form()!.querySelector('textarea')!, 'New words');
		const chip = form()!.querySelector<HTMLButtonElement>('button[aria-label*="Harbor"]');
		chip?.click();
		await type(form()!.querySelector('input')!, 'Jane Renamed');
		form()!.requestSubmit();
		await settle();
		await go('two');
		const writes: string[] = [];
		for (let turn = 0; turn < 6; turn += 1) {
			for (const one of out.splice(0)) {
				writes.push(one.at);
				one.land(row('one', { name: NAMES.one, notes: 'Old' }));
			}
			await settle();
		}
		expect(writes.length).toBeGreaterThan(which === 'tags' ? 0 : 1);
		expect(writes.some((at) => at.endsWith('/one/tags'))).toBe(['people', 'sites'].includes(which));
		for (const at of writes) expect(at).toContain(`/${which}/one`);
	});
});

describe('people: the notes', () => {
	it('saved for the one just left are not drawn on the one open now', async () => {
		await open('people');
		await press('Edit');
		document.querySelector<HTMLFormElement>('form[aria-label^="Editing "]')!.requestSubmit();
		await settle();
		await go('two');
		await press('Cancel');
		sent(/^put \/people\/one$/).land(row('one'));
		await settle();
		await press('Edit');
		document.querySelector<HTMLFormElement>('form[aria-label^="Editing "]')!.requestSubmit();
		await settle();
		expect(sent(/^put \/people\/two$/).body).toMatchObject({ notes: 'About two' });
	});
});

describe('tags: a new name', () => {
	it('for the one just left is not said to have failed while the next one is read', async () => {
		await open('tags');
		await press('Options');
		await press('Rename');
		const box = document.querySelector<HTMLInputElement>('input[maxlength="64"]')!;
		await type(box, 'Harbour');
		await press('Save');
		holding = /^\/tags\/two$/;
		await go('two');
		sent(/^put \/tags\/one$/).land(row('one', { name: 'Harbour' }));
		await settle();
		expect(show.mock.calls.map(([said]) => said)).toEqual(['Tag renamed']);
	});
});
