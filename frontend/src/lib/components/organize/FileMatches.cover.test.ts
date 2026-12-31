/* Matches for one file when something does not go: the boxes that could not be asked, an answer
 * that could not be taken off the file, and an Undo that did not take. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { words } from '$lib/design/testing.svelte';
import type { Match } from '$lib/entity/tagger.svelte';
import FileMatches from './FileMatches.svelte';

const mocks = vi.hoisted(() => ({
	waitingFor: vi.fn(),
	answeredFor: vi.fn(),
	refuse: vi.fn(),
	enrich: vi.fn(),
	undo: vi.fn(),
	show: vi.fn()
}));

vi.mock('$lib/entity/tagger.svelte', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/entity/tagger.svelte')>()),
	waitingFor: mocks.waitingFor,
	answeredFor: mocks.answeredFor,
	refuse: mocks.refuse
}));
vi.mock('$lib/entity/enrich-many.svelte', () => ({ enrichFiles: mocks.enrich }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/api/history', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/history')>()),
	undoDecision: mocks.undo
}));
vi.mock('$lib/settings-ui/stash-boxes.svelte', () => ({
	StashBoxes: class {
		items = [{ id: 'b1', name: 'StashDB', enabled: true, has_key: true, key_ready: true }];
		async load() {}
		follow() {}
	}
}));

const APPLIED = {
	asset_id: 'a1',
	box_id: 'b1',
	box_name: 'StashDB',
	remote_id: 'r1',
	grade: 'certain',
	state: 'applied',
	found_at: 1,
	decided_at: 2,
	art: null,
	record: { name: 'the tide clip', fields: {} },
	changes: [],
	creates: []
} as unknown as Match;

const NOT_ASKED = "Sift couldn't look up this file on your stash-boxes.";

let drawn: Record<string, unknown> | null = null;
const onapplied = vi.fn();

beforeEach(() => {
	vi.useFakeTimers();
	mocks.waitingFor.mockResolvedValue({ matches: [], total: 0 });
	mocks.answeredFor.mockResolvedValue({ matches: [APPLIED], total: 1 });
	mocks.enrich.mockResolvedValue(null);
	mocks.refuse.mockResolvedValue({ decision_id: 'd1' });
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.resetAllMocks();
});

/** Past every look the sheet takes for what a box answers. */
async function settle() {
	await vi.advanceTimersByTimeAsync(20_000);
	flushSync();
}

async function draw() {
	drawn = mount(FileMatches, {
		target: document.body,
		props: { open: true, assetId: 'a1', onapplied }
	}) as Record<string, unknown>;
	flushSync();
	await settle();
}

const text = () => words(document.body);
const problem = () => document.querySelector('[role="alert"]')?.textContent?.trim();
const button = (label: string) =>
	[...document.querySelectorAll<HTMLButtonElement>('button')].find((one) => words(one) === label);

async function press(label: string) {
	const found = button(label);
	if (!found) throw new Error(`no button reading ${label}`);
	found.click();
	await settle();
}

describe('a file that could not be asked about', () => {
	it('is said to be so, never that no stash-box recognized it', async () => {
		mocks.waitingFor.mockRejectedValue(new Error('no'));

		await draw();

		expect(problem()).toBe(NOT_ASKED);
		expect(text()).not.toContain('None of your stash-boxes recognized this file');
		expect(document.querySelector('[aria-busy="true"]')).toBeNull();
	});
});

describe('asking again about a file already answered', () => {
	it("says why it was refused in the server's words, and keeps the answer it had", async () => {
		await draw();
		mocks.enrich.mockResolvedValue('This file has lookups turned off.');

		await press('Identify again');

		expect(mocks.enrich).toHaveBeenLastCalledWith(['a1'], { quiet: true, again: true });
		expect(problem()).toBe('This file has lookups turned off.');
		expect(text()).toContain('StashDB matched the tide clip');
		expect(text()).not.toContain('found nothing new');
	});

	it('says the boxes could not be asked, and may be pressed again', async () => {
		await draw();
		mocks.enrich.mockRejectedValue(new Error('no'));

		await press('Identify again');
		expect(problem()).toBe(NOT_ASKED);

		mocks.enrich.mockResolvedValue(null);
		await press('Identify again');

		expect(problem()).toBeUndefined();
		expect(text()).toContain("Sift looked this file up again and didn't find anything new.");
	});
});

describe('an answer already applied', () => {
	it('stays when it could not be discarded, and nothing is said to have been removed', async () => {
		mocks.refuse.mockRejectedValue(new Error('no'));
		await draw();

		await press('Discard');

		expect(mocks.refuse.mock.calls).toEqual([[[APPLIED]]]);
		expect(problem()).toBe("Sift couldn't discard that match.");
		expect(text()).toContain('StashDB matched the tide clip');
		expect(button('Discard')?.disabled).toBe(false);
		expect(mocks.show).not.toHaveBeenCalled();
		expect(onapplied).not.toHaveBeenCalled();
	});

	it('says so when its Discard could not be undone, and tells the page nothing more', async () => {
		await draw();
		await press('Discard');
		expect(onapplied).toHaveBeenCalledTimes(1);
		mocks.undo.mockRejectedValue(new Error('no'));

		mocks.show.mock.calls[0][1].action.run();
		await settle();

		expect(mocks.undo.mock.calls).toEqual([['d1']]);
		expect(mocks.show).toHaveBeenLastCalledWith("Sift couldn't undo that change", {
			tone: 'error',
			failure: expect.anything()
		});
		expect(onapplied).toHaveBeenCalledTimes(1);
	});
});
