/* The phone's list of screens when the server cannot be asked, a bell while it is watched, and a
 * file whose name could not be read. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/client';
import { screenChanges } from '$lib/library/changes.svelte';
import { RemoteList } from './screens.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), del: vi.fn(), put: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post, del: mocks.del, put: mocks.put }
}));

const LIST = {
	screens: [{ screen: 's1', file: 'a1', heard_seconds_ago: 0, acted_on: null, playing: false }],
	listed_for_seconds: 30,
	not_offering: 0
};

/** What a read of the list, and of a file, answers or throws. */
let list: () => Promise<unknown>;
let file: () => Promise<unknown>;
const reads = () => mocks.get.mock.calls.filter(([path]) => path === '/remote/screens').length;

beforeEach(() => {
	list = async () => LIST;
	file = async () => ({ filename: 'quillmoss.mp4' });
	mocks.get.mockImplementation((path: string) => (path === '/remote/screens' ? list() : file()));
	mocks.put.mockResolvedValue({});
	mocks.del.mockResolvedValue({});
});

afterEach(() => vi.resetAllMocks());

describe('a list that could not be read', () => {
	it.each([
		[new ApiError(403, 'refused', 'This phone was signed out.'), 'This phone was signed out.'],
		[new TypeError('Failed to fetch'), 'Failed to fetch'],
		['no words', 'no words']
	])('says why, and is not taken for a list of none', async (reason, words) => {
		list = () => Promise.reject(reason);
		const phone = new RemoteList(() => 0);

		await expect(phone.load()).rejects.toBe(reason);

		expect(phone.problem).toBe(words);
		expect(phone.read).toBe(false);
	});
});

describe('the bell of the screens', () => {
	it('reads the list again while it is watched, and not before or after', async () => {
		const phone = new RemoteList(() => 0);
		screenChanges.changed();
		expect(reads()).toBe(0);

		const leave = phone.watch();
		expect(reads()).toBe(1);
		screenChanges.changed();
		expect(reads()).toBe(2);

		leave();
		screenChanges.changed();
		expect(reads()).toBe(2);
	});
});

describe('a phone put away while it drives a screen', () => {
	it('lets the screen go, and takes it up again when it is looked at', async () => {
		const seen = vi.spyOn(document, 'visibilityState', 'get').mockReturnValue('visible');
		const phone = new RemoteList(() => 0);
		const held = `/remote/screens/s1/controllers/${phone.controller}`;
		const leave = phone.watch();
		await vi.waitFor(() => expect(mocks.put).toHaveBeenCalledTimes(1));
		expect(mocks.put.mock.calls[0][0]).toBe(held);
		expect(mocks.del).not.toHaveBeenCalled();

		seen.mockReturnValue('hidden');
		document.dispatchEvent(new Event('visibilitychange'));
		expect(mocks.del.mock.calls).toEqual([[held]]);
		expect(reads()).toBe(1);

		seen.mockReturnValue('visible');
		document.dispatchEvent(new Event('visibilitychange'));
		await vi.waitFor(() => expect(mocks.put).toHaveBeenCalledTimes(2));
		expect(reads()).toBe(2);
		leave();
		seen.mockRestore();
	});
});

describe('the name of what a screen plays', () => {
	it('is asked for again on the next read where it could not be had, and once where it was', async () => {
		file = () => Promise.reject(new Error('no'));
		const phone = new RemoteList(() => 0);
		await phone.load();
		await vi.waitFor(() => expect(mocks.get).toHaveBeenCalledWith('/assets/a1'));
		expect(phone.names).toEqual({});

		file = async () => ({ filename: 'quillmoss.mp4' });
		await phone.load();
		await vi.waitFor(() => expect(phone.names).toEqual({ a1: 'quillmoss.mp4' }));
		await phone.load();

		expect(mocks.get.mock.calls.filter(([path]) => path === '/assets/a1')).toHaveLength(2);
	});
});
