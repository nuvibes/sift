/* A studio kept as a Site, an answer taken back from its toast, one refused, and the questions
 * that could not be read. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import { wordsOf } from '$lib/components/common/toast-pieces';
import { words } from '$lib/design/testing.svelte';
import { libraryChanges } from '$lib/library/changes.svelte';
import StudiosPanel from './StudiosPanel.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), show: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

const question = (id: string, name: string) => ({
	id,
	name,
	files: 1,
	scenes: 1200,
	credited: 2,
	others: 1,
	site: 'Quillhouse',
	handle: 'quillmoss',
	store: false
});

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;
/** The questions the server holds now, and how many times it was asked for them. */
let waiting: ReturnType<typeof question>[];
let reads: number;

beforeEach(() => {
	waiting = [question('s/1', 'Esme Wrenfield'), question('s2', 'Nadia Vance')];
	reads = 0;
	mocks.get.mockImplementation(async () => {
		reads += 1;
		return { items: waiting, total: waiting.length, offset: 0 };
	});
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function draw() {
	host = document.body.appendChild(document.createElement('div'));
	drawn = mount(StudiosPanel, { target: host }) as Record<string, unknown>;
	await settle();
}

const cards = () => [...host.querySelectorAll<HTMLElement>('li')];
const yes = (card: HTMLElement) =>
	[...card.querySelectorAll<HTMLButtonElement>('button')].find(
		(one) => words(one) === 'Yes, a username'
	)!;

async function no(card: HTMLElement) {
	card
		.querySelector('.split .trail button')!
		.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	await settle();
	const row = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
		(one) => words(one) === "No, it's a Site"
	);
	row!.click();
	await settle();
}

/** What each toast read, and what its button does. */
const toasts = () => mocks.show.mock.calls.map(([said]) => wordsOf(said));
const undo = () => mocks.show.mock.calls[0][1].action.run() as void;

describe('No, it is a Site', () => {
	beforeEach(async () => {
		await draw();
		mocks.post.mockImplementation(async (path: string) => {
			if (path.endsWith('/undo')) {
				waiting = [question('s/1', 'Esme Wrenfield'), ...waiting];
				return { undone: 1 };
			}
			waiting = waiting.slice(1);
			return { receipt_id: 'r-1', said: 'Kept as a Site' };
		});
		await no(cards()[0]);
	});

	it('keeps the Site, says so, and leaves the questions still to answer', () => {
		expect(mocks.post.mock.calls).toEqual([['/stash-boxes/creator-sites/s%2F1/site', {}]]);
		expect(toasts()).toEqual(['Kept as a Site']);
		expect(cards()).toHaveLength(1);
		expect(words(host)).toContain('1 Site to check');
		expect(words(host)).not.toContain('Esme Wrenfield');
	});

	it('is asked again once it is taken back from the toast', async () => {
		undo();
		await settle();

		expect(mocks.post).toHaveBeenLastCalledWith('/workbench/decisions/r-1/undo', {});
		expect(toasts()).toEqual(['Kept as a Site', 'Undone']);
		expect(cards()).toHaveLength(2);
		expect(words(cards()[0])).toContain('Esme Wrenfield');
	});

	it('says there was nothing to take back where the server put nothing back', async () => {
		mocks.post.mockResolvedValue({ undone: 0 });

		undo();
		await settle();

		expect(toasts().at(-1)).toBe("Sift couldn't undo that change");
	});
});

it('names the Site whose answer was refused, and leaves its question to answer again', async () => {
	mocks.post.mockRejectedValue(new Error('no'));
	await draw();

	yes(cards()[0]).click();
	await settle();

	expect(mocks.show).toHaveBeenCalledTimes(1);
	expect(toasts()).toEqual(["Esme Wrenfield couldn't be changed. Try again."]);
	expect(mocks.show.mock.calls[0][1]).toEqual({ tone: 'error', failure: expect.anything() });
	expect(cards()).toHaveLength(2);
	expect(yes(cards()[0]).disabled).toBe(false);
	expect(reads).toBe(1);
});

it('says the questions could not be read, until the library moves and they can', async () => {
	const answering = mocks.get.getMockImplementation()!;
	mocks.get.mockRejectedValue(new Error('no'));
	await draw();
	expect(host.querySelector('[role="alert"]')?.textContent?.trim()).toContain(
		"Sites couldn't be loaded. Reload the page to try again."
	);

	mocks.get.mockImplementation(answering);
	libraryChanges.changed();

	await vi.waitFor(() => {
		flushSync();
		expect(cards()).toHaveLength(2);
	});
	expect(host.querySelector('[role="alert"]')).toBeNull();
	expect(words(host)).toContain('2 Sites to check');
	expect(words(cards()[0])).toContain('1 file. Esme Wrenfield is named as a person in 2 of 1,200');
	expect(words(cards()[0])).toContain('This Site links to quillmoss on Quillhouse.');
});
