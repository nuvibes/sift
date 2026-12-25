/* The account's answers about the interface, each kept under its own key and read back. */
import { beforeEach, describe, expect, it, vi } from 'vitest';
import {
	askBeforeChipRemove,
	chipRemoveSkipped,
	exportWay,
	markSeen,
	noteFolderUse,
	pinnedFilterTypes,
	recallInterfaceState,
	recentFolders,
	rememberExportWay,
	rememberPinnedFilterTypes,
	rereadInterfaceState,
	seenFor,
	skipChipRemoveConfirm
} from './interface-state.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), put: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, put: mocks.put }
}));

/** The account's document as the server holds it, which a write changes. */
let account: Record<string, string>;

beforeEach(() => {
	account = {};
	rereadInterfaceState();
	mocks.get.mockReset().mockImplementation(async () => ({ state: { ...account } }));
	mocks.put
		.mockReset()
		.mockImplementation(async (_path: string, { body }: { body: { state: object } }) => {
			Object.assign(account, body.state);
			return {};
		});
});

/** The page loaded afresh: nothing held but what the account says. */
async function reopened() {
	rereadInterfaceState();
	await recallInterfaceState();
}

describe('whether taking a chip off asks first', () => {
	it('is asked until somebody says not to, and again once they turn that back on', async () => {
		await reopened();
		expect(chipRemoveSkipped()).toBe(false);

		skipChipRemoveConfirm();
		expect(chipRemoveSkipped()).toBe(true);
		await reopened();
		expect(chipRemoveSkipped()).toBe(true);

		askBeforeChipRemove();
		expect(chipRemoveSkipped()).toBe(false);
		await reopened();
		expect(chipRemoveSkipped()).toBe(false);
	});
});

describe('who an export of faces starts with', () => {
	it('is everyone until the account says nobody, and for any answer it does not know', async () => {
		expect(exportWay()).toBe('except');
		account['faces.export_way'] = 'some';
		await reopened();
		expect(exportWay()).toBe('except');

		rememberExportWay('only');
		await reopened();
		expect(exportWay()).toBe('only');

		rememberExportWay('except');
		await reopened();
		expect(exportWay()).toBe('except');
	});
});

describe('the pinned filter types', () => {
	it('come back in the order pinned, one list for every page', async () => {
		await reopened();

		rememberPinnedFilterTypes(['tag', 'site']);
		await reopened();

		expect(pinnedFilterTypes()).toEqual(['tag', 'site']);
		expect(account['filters.pinned']).toBe('tag,site');
	});

	it('start from what each wall once kept, and stop reading those at the first change', async () => {
		account = { 'filters.pinned.asset': 'rating,tags', 'filters.pinned.person': 'tags,site' };
		await reopened();
		expect(pinnedFilterTypes()).toEqual(['rating', 'tags', 'site']);

		rememberPinnedFilterTypes([]);
		expect(pinnedFilterTypes()).toEqual([]);
		await reopened();
		expect(pinnedFilterTypes()).toEqual([]);
		expect(account['filters.pinned.asset']).toBe('');
		expect(account['filters.pinned.person']).toBe('');
	});
});

describe('a tip shown once', () => {
	it('is seen for the occasion it was marked with, until it is unmarked', async () => {
		expect(await seenFor('swap.tour')).toBeNull();

		markSeen('swap.tour', '2');
		await reopened();
		expect(await seenFor('swap.tour')).toBe('2');
		expect(await seenFor('other.tour')).toBeNull();

		markSeen('swap.tour', '');
		await reopened();
		expect(await seenFor('swap.tour')).toBeNull();
	});

	it('is never said to be unseen while the account could not be read', async () => {
		mocks.get.mockRejectedValue(new Error('no'));

		await expect(seenFor('swap.tour')).rejects.toThrow("couldn't be read");
	});
});

describe('the folders used last', () => {
	it('are the five last used, the newest first, each once', async () => {
		account['recent.folders'] = 'f1,f2,f3,f4,f5';
		await reopened();

		noteFolderUse('f3');
		noteFolderUse('f6');
		noteFolderUse('');

		expect(recentFolders()).toEqual(['f6', 'f3', 'f1', 'f2', 'f4']);
		expect(account['recent.folders']).toBe('f6,f3,f1,f2,f4');
	});
});

it('keeps an answer on this page when the account would not take it', async () => {
	await reopened();
	mocks.put.mockRejectedValue(new Error('no'));

	rememberExportWay('only');
	await Promise.resolve();

	expect(exportWay()).toBe('only');
	expect(account).toEqual({});
});
