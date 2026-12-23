/* A library folder the server will not take: what comes back for the box it was typed in. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/client';
import { session, type Viewer } from '$lib/shell/session.svelte';
import { UNREACHABLE } from '$lib/shell/unreachable';
import { Library } from './library.svelte';

const mocks = vi.hoisted(() => ({ get: vi.fn(), post: vi.fn(), show: vi.fn() }));

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get: mocks.get, post: mocks.post }
}));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));

beforeEach(() => {
	session.viewer = { role: 'admin' } as Viewer;
});

afterEach(() => {
	session.viewer = undefined;
	vi.resetAllMocks();
});

it("answers the server's own words for a folder it refuses, and says nothing elsewhere", async () => {
	const words = 'This folder is inside a library folder Sift already reads.';
	mocks.post.mockRejectedValue(new ApiError(409, 'Conflict', words));
	const library = new Library();

	expect(await library.addRoot('/media/marram')).toBe(words);

	expect(mocks.show).not.toHaveBeenCalled();
	expect(mocks.get).not.toHaveBeenCalled();
	expect(library.busy).toBe(false);
});

it('answers that Sift could not be reached when nothing answered', async () => {
	mocks.post.mockRejectedValue(new TypeError('Failed to fetch'));

	expect(await new Library().addRoot('/media/marram')).toBe(UNREACHABLE);
});
