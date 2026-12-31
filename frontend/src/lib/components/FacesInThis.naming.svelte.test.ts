/*
 * Naming a face on a file's strip and taking a name off it, a photograph's card opening the face's
 * group, and what the strip says when discarding or deleting a face is refused.
 */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

const who = vi.hoisted(() => ({ isAdmin: true }));
const said = vi.hoisted(() => [] as unknown[]);
let offered: { label: string; run: () => void } | undefined;
const faces = vi.hoisted(() => ({
	list: [] as Record<string, unknown>[],
	named: { changed: 1, skipped: 0, offered: 0 } as Record<string, number>,
	refuse: false
}));

vi.mock('$lib/shell/session.svelte', () => ({ session: who }));
vi.mock('$app/navigation', () => ({ goto: vi.fn(), beforeNavigate: vi.fn() }));
vi.mock('$app/paths', () => ({ resolve: (path: string) => path }));
vi.mock('$lib/shell/toasts.svelte', () => ({
	toasts: {
		show: (words: unknown, options?: { action?: { label: string; run: () => void } }) => {
			said.push(words);
			offered = options?.action;
		}
	}
}));

const refusing = async <T>(answer: T): Promise<T> => {
	if (faces.refuse) throw new Error('down');
	return answer;
};

vi.mock('$lib/people/faces.svelte', () => ({
	facesOf: vi.fn(async () => ({ faces: faces.list, looked: true })),
	formatRange: () => '0:00 to 0:02',
	cropUrl: () => '/api/faces/t1/crop',
	nameFaces: vi.fn(async () => refusing(faces.named)),
	rejectFace: vi.fn(async () => refusing({ changed: 1, decision_id: 'receipt-1' })),
	removeFaces: vi.fn(async () => refusing({ changed: 1, skipped: 0, offered: 0 })),
	setAsideFaces: vi.fn(async () => refusing({ changed: 1, skipped: 0, offered: 0 }))
}));
vi.mock('$lib/jobs/run-now.svelte', () => ({
	loadRunNowGroups: vi.fn(),
	runNow: vi.fn(async () => {}),
	runNowGroups: () => []
}));
vi.mock('$lib/people/people.svelte', () => ({
	peopleNamed: vi.fn(async () => []),
	people: {
		items: [{ id: 'p1', name: 'Fenn Marchetti', asset_count: 2 }],
		load: vi.fn(async () => {}),
		create: vi.fn(async () => ({ id: 'p2', name: 'Esme Wrenfield' }))
	}
}));
vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async () => ({ state: {} })),
		put: vi.fn(async () => ({})),
		post: vi.fn(async () => ({}))
	},
	request: vi.fn(async () => ({})),
	ApiError: class extends Error {}
}));

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import FacesInThis from './FacesInThis.svelte';
import { goto } from '$app/navigation';
import { api } from '$lib/api/client';
import { facesOf, nameFaces, rejectFace } from '$lib/people/faces.svelte';
import { pileHref } from '$lib/organize/addresses';
import { rereadInterfaceState } from '$lib/shell/interface-state.svelte';

function face(over: Record<string, unknown> = {}) {
	return {
		track_id: 't1',
		asset_id: 'asset-1',
		person_id: null,
		person_name: null,
		started_ms: 0,
		ended_ms: 2_000,
		picture_ms: 1_500,
		art: null,
		pile_id: null,
		pile_status: null,
		...over
	};
}

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.clearAllMocks();
	who.isAdmin = true;
	faces.list = [face()];
	faces.named = { changed: 1, skipped: 0, offered: 0 };
	faces.refuse = false;
	said.length = 0;
	rereadInterfaceState();
	for (const name of ['setPointerCapture', 'releasePointerCapture', 'hasPointerCapture'] as const) {
		if (!(name in Element.prototype)) {
			Object.defineProperty(Element.prototype, name, { value: () => false, writable: true });
		}
	}
});

afterEach(() => {
	if (mounted) unmount(mounted);
	mounted = null;
	phoneWidth.yes = false;
	host?.remove();
	document.body.innerHTML = '';
});

async function settle() {
	for (let turn = 0; turn < 8; turn += 1) {
		await Promise.resolve();
		flushSync();
	}
	await new Promise((done) => setTimeout(done, 0));
	flushSync();
}

async function strip(more: Record<string, unknown> = {}) {
	host = document.createElement('div');
	document.body.append(host);
	mounted = mount(FacesInThis, { target: host, props: { id: 'asset-1', ...more } });
	await settle();
}

const words = (one: Element) => (one.textContent ?? '').replace(/[\uE000-\uF8FF]/g, '').trim();

function verb(label: string): HTMLButtonElement {
	const found = host.querySelector(`.doings [aria-label="${label}"]`)?.closest('button');
	if (!found) throw new Error(`no ${label} on the card`);
	return found as HTMLButtonElement;
}

function sheetButton(name: string): HTMLButtonElement {
	const found = [...document.querySelectorAll<HTMLButtonElement>('.sheet button')].find(
		(one) => words(one) === name
	);
	if (!found) throw new Error(`no ${name} in the sheet`);
	return found;
}

const text = (words: unknown) =>
	typeof words === 'string'
		? words
		: (words as (string | { text: string })[])
				.map((part) => (typeof part === 'string' ? part : part.text))
				.join('');

async function nameAs(person: string) {
	verb('Add as person').click();
	await settle();
	[...document.querySelectorAll<HTMLButtonElement>('.sheet li button')]
		.find((one) => words(one).includes(person))
		?.click();
	flushSync();
	sheetButton('Name this face').click();
	await settle();
}

describe('naming a face', () => {
	it('names that one face for the person chosen, and says who it is now', async () => {
		await strip();

		await nameAs('Fenn Marchetti');

		expect(nameFaces).toHaveBeenCalledWith(['t1'], { personId: 'p1' }, true);
		expect(said.map(text)).toContain('That face is Fenn Marchetti now');
	});

	it('says how many more were grouped with it, with a way to their page', async () => {
		faces.named = { changed: 5, skipped: 0, offered: 0 };
		await strip();

		await nameAs('Fenn Marchetti');

		expect(said.map(text)[0]).toContain('4 more faces from the same group are named too.');
	});

	it('says when the face already had a name', async () => {
		faces.named = { changed: 0, skipped: 0, offered: 0 };
		await strip();

		await nameAs('Fenn Marchetti');

		expect(said.map(text)).toContain('That face already has a name');
	});

	it('says so when the face could not be named', async () => {
		await strip();
		faces.refuse = true;

		await nameAs('Fenn Marchetti');

		expect(said.map(text)).toContain("Sift couldn't name that face");
	});
});

describe('taking a name off', () => {
	beforeEach(() => {
		faces.list = [face({ person_id: 'p1', person_name: 'Fenn Marchetti' })];
	});

	it('takes the name off the face, in the name it wears', async () => {
		await strip();

		verb('Clear the name Fenn Marchetti').click();
		await settle();

		expect(rejectFace).toHaveBeenCalledWith('t1', 'p1');
		expect(said.map(text)).toContain("That face's name is cleared");

		vi.mocked(api.post).mockResolvedValueOnce({ undone: true, put_back: 1, of: 1 });
		const reads = vi.mocked(facesOf).mock.calls.length;
		expect(offered?.label).toBe('Undo');
		offered?.run();
		await settle();
		expect(api.post).toHaveBeenCalledWith('/workbench/decisions/receipt-1/undo', {});
		expect(vi.mocked(facesOf).mock.calls).toHaveLength(reads + 1);
	});

	it('says so when the name could not be taken off', async () => {
		faces.refuse = true;
		await strip();

		verb('Clear the name Fenn Marchetti').click();
		await settle();

		expect(said.map(text)).toContain("Sift couldn't clear that face's name");
	});
});

describe("a photograph's card", () => {
	it("opens the face's group", async () => {
		faces.list = [face({ pile_id: 'pile-4', pile_status: 'open' })];
		await strip();

		host
			.querySelector<HTMLButtonElement>('[aria-label="Show the face group for this face"]')
			?.click();
		await settle();

		expect(vi.mocked(goto)).toHaveBeenCalledWith(pileHref({ id: 'pile-4', status: 'open' }));
	});
});

describe('discarding and deleting, refused', () => {
	it('says a face could not be discarded', async () => {
		faces.refuse = true;
		await strip();

		verb('Discard').click();
		await settle();
		sheetButton('Discard').click();
		await settle();

		expect(said.map(text)).toContain("Sift couldn't discard that face");
	});

	it('says a face could not be deleted', async () => {
		faces.refuse = true;
		await strip();

		verb('Delete').click();
		await settle();
		sheetButton('Delete').click();
		await settle();

		expect(said.map(text)).toContain("Sift couldn't delete that face");
	});
});

describe('the faces on a phone', () => {
	const rows = () => [...host.querySelectorAll<HTMLElement>('.listed > li > *')];
	const items = () => [...document.querySelectorAll<HTMLElement>('.menu-sheet [role="menuitem"]')];
	const first = (one: HTMLElement) => words(one.querySelector('.said span') ?? one);

	async function open(row: HTMLElement) {
		row.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
		await settle();
	}

	beforeEach(() => {
		phoneWidth.yes = true;
	});

	it('are rows with a name each, whose press opens what can be done', async () => {
		const onseek = vi.fn();
		faces.list = [
			face({ attribution: 'suggested', person_id: 'p1', person_name: 'Wren Halloway' }),
			face({ track_id: 't2', turned: true })
		];
		await strip({ seekable: true, onseek });
		expect(rows().map((one) => words(one.querySelector('.called')!))).toEqual([
			'Wren Halloway',
			'Not named yet'
		]);
		expect(rows()[1].querySelector('.turned')).not.toBeNull();
		expect(host.querySelector('.doings')).toBeNull();

		await open(rows()[0]);
		expect(items().map(first)).toEqual([
			expect.stringMatching(/^Play from /),
			'Show this Person',
			'Add as person',
			'Clear the name Wren Halloway',
			'Delete',
			'Discard'
		]);
		expect(words(items()[4])).toContain(
			"Permanently delete this if it isn't a face, or if it's too blurry to recognize"
		);
		items()[0].click();
		await settle();
		expect(onseek).toHaveBeenCalledExactlyOnceWith({ ms: 1_500 });
	});

	it('give a guest the doors alone, and no press where there are none', async () => {
		who.isAdmin = false;
		faces.list = [face({ pile_id: 'pile-9', pile_status: 'open' }), face({ track_id: 't2' })];
		await strip();
		expect(rows()[1].tagName).toBe('DIV');
		await open(rows()[0]);
		expect(items().map(first)).toEqual(['Show the face group']);
	});

	it('draw the first few of many, and the rest on a press', async () => {
		faces.list = Array.from({ length: 8 }, (_, at) => face({ track_id: `t${at}` }));
		await strip();
		expect(rows()).toHaveLength(5);
		expect(words(host)).toContain('5 of 8 faces');
		[...host.querySelectorAll('button')].find((one) => words(one) === 'Show 3 more')!.click();
		await settle();
		expect(rows()).toHaveLength(8);
	});
});
