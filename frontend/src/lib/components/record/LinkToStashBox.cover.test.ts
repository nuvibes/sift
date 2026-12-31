/* The look-up sheet's own search, the usernames already here, and where a refusal is said once the
 * sheet is gone. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';

import { api, ApiError } from '$lib/api/client';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import { fields } from '$lib/entity/records.svelte';
import LinkToStashBox from './LinkToStashBox.svelte';

const mocks = vi.hoisted(() => ({ show: vi.fn() }));

vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

const FOUND = {
	source_id: 'b1',
	source_name: 'StashDB',
	remote_id: 'r1',
	subject: 'person',
	name: 'Esme Wrenfield',
	disambiguation: null,
	image_url: '/picture/r1',
	file_count: null,
	every_word: true,
	fields: {
		accounts: [
			{ site: 'Quillhouse', handle: 'QuillMoss' },
			{ site: 'Quillhouse', handle: 'quillmoss2' }
		]
	}
};

let drawn: Record<string, unknown> | undefined;
/** What each search was asked for, and what the next one throws. */
let searched: unknown[];
let refused: Error | null;
/** The logo the entry's site ships with, where it has one. */
let logo: string | null;
/** How a take is answered; by default at once. */
let take: () => Promise<unknown>;
const taken: unknown[] = [];

beforeEach(() => {
	searched = [];
	refused = null;
	logo = null;
	taken.length = 0;
	take = () => Promise.resolve({ fields: 0 });
	vi.spyOn(api, 'get').mockImplementation((async (
		path: string,
		options?: { query?: { term?: string } }
	) => {
		if (path.startsWith('/stash-boxes/search')) {
			searched.push(options?.query?.term);
			if (refused) throw refused;
			return {
				answers: [
					{
						box_id: 'b1',
						box_name: 'StashDB',
						problem: null,
						records: [{ ...FOUND, icon_slug: logo }]
					}
				]
			};
		}
		if (path.startsWith('/stash-boxes/links')) return { links: [], made_by: null };
		return { boxes: [] };
	}) as never);
	vi.spyOn(api, 'post').mockImplementation((async (path: string, options?: { body?: unknown }) => {
		if (!path.endsWith('/take')) return {};
		taken.push(options?.body);
		return take();
	}) as never);
	vi.spyOn(api, 'put').mockResolvedValue({});
	vi.spyOn(fields, 'of').mockReturnValue([
		{ key: 'accounts', subject: 'person', label: 'Usernames', kind: 'accounts', editable: false }
	] as never);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
	vi.unstubAllGlobals();
	mocks.show.mockReset();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function draw(values: Record<string, unknown> = {}) {
	const props = reactiveProps({
		open: true,
		subject: 'person' as const,
		id: 'p1',
		name: 'Esme Wrenfield',
		values
	});
	drawn = mount(LinkToStashBox, { target: document.body, props });
	await settle();
	return props;
}

const text = () => words(document.body);
const problem = () => document.querySelector('[role="dialog"] [role="alert"]')?.textContent?.trim();
const box = () =>
	document.querySelector<HTMLInputElement>('input[aria-label="Name to search for"]')!;

async function searchFor(name: string) {
	box().value = name;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	box().form!.requestSubmit();
	await settle();
}

async function press(label: string) {
	const button = [...document.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => words(one) === label
	);
	if (!button) throw new Error(`no button reading ${label}`);
	button.click();
	await settle();
}

async function pick() {
	document.querySelector<HTMLElement>('.found button')!.click();
	await settle();
}

describe('searching', () => {
	it('asks for the name already here, then for what was typed instead', async () => {
		await draw();
		expect(searched).toEqual(['Esme Wrenfield']);

		await searchFor('  quillmoss ');

		expect(searched).toEqual(['Esme Wrenfield', 'quillmoss']);
		expect(text()).toContain('StashDB');
	});

	it('asks nothing for an empty name', async () => {
		await draw();

		await searchFor('   ');

		expect(searched).toEqual(['Esme Wrenfield']);
	});

	it("says why it was refused in the server's words, until the next search works", async () => {
		refused = new ApiError(409, 'Conflict', 'This person has lookups turned off.');
		await draw();
		expect(problem()).toBe('This person has lookups turned off.');
		expect(document.querySelector('.answers')).toBeNull();

		refused = null;
		await searchFor('quillmoss');

		expect(problem()).toBeUndefined();
		expect(document.querySelectorAll('.found > li')).toHaveLength(1);
	});

	it("draws a site's own logo, and the box's picture where the logo will not load", async () => {
		const asked: string[] = [];
		vi.stubGlobal(
			'Image',
			class {
				onload: (() => void) | null = null;
				onerror: (() => void) | null = null;
				set src(address: string) {
					asked.push(address);
					const loads = address === '/picture/r1';
					queueMicrotask(() => (loads ? this.onload?.() : this.onerror?.()));
				}
			}
		);
		logo = 'quillhouse';

		await draw();

		await vi.waitFor(() => {
			flushSync();
			const picture = document.querySelector('.found .avatar img');
			expect(picture?.getAttribute('src')).toBe('/picture/r1');
			expect(picture?.getAttribute('loading')).toBe('lazy');
		});
		expect(asked).toHaveLength(2);
		expect(asked[0]).toContain('quillhouse');
	});
});

describe('the usernames of an entry', () => {
	it('start unticked where this person has them already, whatever the case, and say so beside', async () => {
		await draw({ accounts: [{ site: 'Quillhouse', handle: 'quillmoss' }] });
		await pick();

		const ticked = [...document.querySelectorAll('.theirs button.box')].map((one) => [
			one.getAttribute('aria-label'),
			one.classList.contains('on')
		]);
		expect(ticked).toEqual([
			['Add QuillMoss on Quillhouse from StashDB', false],
			['Add quillmoss2 on Quillhouse from StashDB', true]
		]);
		expect([...document.querySelectorAll('.mine.addresses > li')].map(words)).toEqual([
			'quillmoss Quillhouse'
		]);

		await press('Use selected details');

		expect(taken).toEqual([{ keys: [], accounts: [{ site: 'Quillhouse', handle: 'quillmoss2' }] }]);
	});

	it('are held apart by their site', async () => {
		await draw({ accounts: [{ site: 'another site', handle: 'quillmoss' }] });
		await pick();

		const ticks = [...document.querySelectorAll('.theirs button.box')];
		expect(ticks.map((one) => one.classList.contains('on'))).toEqual([true, true]);
	});
});

describe('a take that is refused', () => {
	let refuse: (reason: Error) => void;
	const REASON = new ApiError(502, 'bad gateway', 'StashDB did not answer.');

	async function sent() {
		take = () => new Promise((_, reject) => (refuse = reject));
		const props = await draw();
		await pick();
		await press('Use selected details');
		expect(taken).toHaveLength(1);
		return props;
	}

	it('is said in the sheet while it is still open on that record', async () => {
		await sent();

		refuse(REASON);
		await settle();

		expect(problem()).toBe('StashDB did not answer.');
		expect(mocks.show).not.toHaveBeenCalled();
	});

	it('is said in a toast once the sheet was closed', async () => {
		const props = await sent();
		props.open = false;
		await settle();

		refuse(REASON);
		await settle();

		expect(mocks.show.mock.calls).toEqual([
			['StashDB did not answer.', { tone: 'error', failure: expect.anything() }]
		]);
	});

	it('is said in a toast, not in a sheet since opened on another record', async () => {
		const props = await sent();
		props.open = false;
		await settle();
		props.id = 'p2';
		props.name = 'Nadia Vance';
		props.open = true;
		await settle();

		refuse(REASON);
		await settle();

		expect(problem()).toBeUndefined();
		expect(mocks.show.mock.calls).toEqual([
			['StashDB did not answer.', { tone: 'error', failure: expect.anything() }]
		]);
	});
});
