/* A folder whose answer is refused, the files that do not match past the first few of them, and
 * a name given with Enter. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, tick, unmount } from 'svelte';
import type { Proposal } from '$lib/search/suggestions.svelte';
import { words } from '$lib/design/testing.svelte';
import FolderSuggestions from './FolderSuggestions.svelte';

const mocks = vi.hoisted(() => ({
	suggestions: vi.fn(),
	confirm: vi.fn(),
	reject: vi.fn(),
	say: vi.fn(),
	names: vi.fn(),
	show: vi.fn(),
	decided: vi.fn()
}));

vi.mock('$lib/search/suggestions.svelte', () => ({
	SUGGESTIONS_PER_PAGE: 50,
	suggestions: mocks.suggestions,
	confirmSuggestion: mocks.confirm,
	rejectSuggestion: mocks.reject,
	sayWhoAFolderIs: mocks.say
}));
vi.mock('$lib/search/search.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/search/search.svelte')>()),
	suggestionsFor: mocks.names
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/organize/organize.svelte', () => ({
	decided: mocks.decided,
	waiting: { count: 0, check: () => {} }
}));

function proposal(over: Partial<Proposal> = {}): Proposal {
	return {
		id: 'claim-1',
		kind: 'person',
		proposed: 'nadia vance',
		evidence: 'face_group',
		faces: 'read',
		folder: 'nadia vance',
		folder_id: 'folder-1',
		path: 'models/nadia vance',
		files: 47,
		art: {},
		group_id: 'pile-1',
		face_id: null,
		face_art: null,
		near_miss: null,
		site: null,
		is_username: false,
		dissenting: [],
		dissenting_total: over.dissenting?.length ?? 0,
		per_file: [],
		cover: '',
		...over
	};
}

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;

beforeEach(() => {
	mocks.suggestions.mockResolvedValue({ proposals: [proposal()], total: 1, offset: 0 });
	mocks.names.mockResolvedValue([]);
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	vi.resetAllMocks();
});

async function settle() {
	for (let turn = 0; turn < 10; turn += 1) await tick();
	flushSync();
}

async function render() {
	host = document.body.appendChild(document.createElement('div'));
	mounted = mount(FolderSuggestions, { target: host }) as Record<string, unknown>;
	await settle();
}

const button = (label: string) =>
	[...host.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === label);

async function press(label: string) {
	const found = button(label);
	if (!found) throw new Error(`no button reading ${label}`);
	found.click();
	await settle();
}

async function behind(label: string) {
	host
		.querySelector('.split .trail button')
		?.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true, button: 0 }));
	await settle();
	const row = [...document.querySelectorAll<HTMLElement>('[role="menuitem"]')].find(
		(one) => words(one) === label
	);
	if (!row) throw new Error(`no answer reading ${label}`);
	row.click();
	await settle();
}

const box = () => host.querySelector<HTMLInputElement>('.correction input')!;

async function nameThem(name: string) {
	await behind('Someone else');
	box().value = name;
	box().dispatchEvent(new Event('input', { bubbles: true }));
	await settle();
	box().dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }));
	await settle();
}

describe('an answer the server refuses', () => {
	const ANSWERS = [
		['a yes', mocks.confirm, () => press('Yes, a Person')],
		['a no', mocks.reject, () => behind('No, not a Person')],
		['a name', mocks.say, () => nameThem('Esme Wrenfield')]
	] as const;

	it.each(ANSWERS)('says why for %s, and keeps the card ready to answer', async (_, ask, give) => {
		ask.mockRejectedValue(new Error('That folder has moved.'));
		await render();

		await give();

		expect(ask).toHaveBeenCalledTimes(1);
		expect(mocks.show.mock.calls).toEqual([
			['That folder has moved.', { tone: 'error', failure: expect.anything() }]
		]);
		expect(mocks.decided).not.toHaveBeenCalled();
		expect(mocks.suggestions).toHaveBeenCalledTimes(1);
		expect(button('Yes, a Person')?.disabled).toBe(false);
	});

	it.each(ANSWERS)('says %s was not saved where no reason came', async (_, ask, give) => {
		ask.mockRejectedValue('no reason');
		await render();

		await give();

		expect(mocks.show.mock.calls).toEqual([
			["Sift couldn't save that answer", { tone: 'error', failure: expect.anything() }]
		]);
	});

	it('leaves the name that was typed in its box', async () => {
		mocks.say.mockRejectedValue(new Error('That folder has moved.'));
		await render();

		await nameThem('Esme Wrenfield');

		expect(box().value).toBe('Esme Wrenfield');
	});
});

it('takes a name on Enter, and closes its box once it is saved', async () => {
	mocks.say.mockResolvedValue({ files: 3, decision_id: 'd1', person_id: 'p1' });
	await render();

	await nameThem(' Esme Wrenfield ');

	expect(mocks.say.mock.calls).toEqual([['folder-1', 'Esme Wrenfield']]);
	expect(mocks.decided).toHaveBeenCalledTimes(1);
	expect(box()).toBeNull();
});

describe('the files that do not match', () => {
	const files = (count: number) => Array.from({ length: count }, (_, at) => `file-${at}`);
	const tiles = () => host.querySelectorAll('button[aria-label="Include this file"]');

	it('are the first few, with as many again one press away', async () => {
		mocks.suggestions.mockResolvedValue({
			proposals: [proposal({ dissenting: files(8) })],
			total: 1,
			offset: 0
		});
		await render();
		await press("8 files don't match");
		expect(tiles()).toHaveLength(5);

		await press('Show 3 more');

		expect(tiles()).toHaveLength(8);
		expect(button('Show 3 more')).toBeUndefined();
	});

	it("scroll inside the card once there are many, and never take the dialog's class", async () => {
		mocks.suggestions.mockResolvedValue({
			proposals: [proposal({ dissenting: files(30) })],
			total: 1,
			offset: 0
		});
		await render();
		await press("30 files don't match");
		await press('Show 5 more');
		await press('Show 10 more');
		await press('Show 10 more');

		expect(tiles()).toHaveLength(30);
		// `.sheet` is the dialog's own class in the app's stylesheet: it would lift this off the card.
		expect(host.querySelector('.odd.sheet')).toBeNull();
		expect(host.querySelector('.odd.tall')).not.toBeNull();
	});

	it('are all there at once where they fit', async () => {
		mocks.suggestions.mockResolvedValue({
			proposals: [proposal({ dissenting: files(5) })],
			total: 1,
			offset: 0
		});
		await render();
		await press("5 files don't match");

		expect(tiles()).toHaveLength(5);
		expect(words(host)).not.toContain('more');
	});
});
