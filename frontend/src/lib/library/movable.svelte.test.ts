/* Where a file can be moved to: only folders the disk lets Sift write in. */
import { expect, it, vi } from 'vitest';
import { ApiError } from '$lib/api/client';

const get = vi.hoisted(() => vi.fn());

vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get }
}));

import { movable } from './movable.svelte';

it('leaves out a folder the server says Sift may not write in', async () => {
	get.mockImplementation(async (path: string) =>
		path === '/library/roots'
			? { roots: [{ id: 'r1', name: 'Media' }] }
			: {
					folders: [
						{
							id: 'a',
							root_id: 'r1',
							parent_id: null,
							name: 'Clips',
							rel_path: 'Clips',
							writable: true
						},
						{
							id: 'b',
							root_id: 'r1',
							parent_id: null,
							name: 'Kept',
							rel_path: 'Kept',
							writable: false
						}
					]
				}
	);
	movable.forget();
	await movable.ensure();

	expect(get).toHaveBeenCalledWith('/library/folders', { query: { writable: true, wait: false } });
	expect(get).toHaveBeenCalledTimes(2);
	expect(movable.folders).toEqual([{ id: 'a', name: 'Clips', path: 'Media/Clips' }]);
});

it('lists the folders before their shares have answered, then leaves out what may not be written in', async () => {
	const folder = (id: string, writable: boolean | null) => ({
		...{ id, root_id: 'r1', parent_id: null, name: id, rel_path: id, writable }
	});
	let shares: (value: unknown) => void = () => {};
	get.mockImplementation((path: string, asked?: { query?: { wait?: boolean } }) => {
		if (path === '/library/roots') return Promise.resolve({ roots: [{ id: 'r1', name: 'Nas' }] });
		if (asked?.query?.wait === false)
			return Promise.resolve({ folders: [folder('near', true), folder('share', null)] });
		return new Promise((resolve) => (shares = resolve));
	});
	movable.forget();
	await movable.ensure();
	expect(movable.folders.map((one) => one.id)).toEqual(['near', 'share']);

	shares({ folders: [folder('near', true), folder('share', false)] });
	await movable.heard;
	expect(movable.folders.map((one) => one.id)).toEqual(['near']);
});

it('says a failed read, and takes a refusal as a list read with nothing in it', async () => {
	get.mockRejectedValue(new Error('500'));
	movable.forget();
	await movable.ensure();
	expect(movable.foldersRead).toBe('failed');

	get.mockRejectedValue(new ApiError(403, 'Forbidden'));
	movable.forget();
	await movable.ensure();
	expect(movable.foldersRead).toBe('read');
	expect(movable.folders).toEqual([]);
});

it('hands a second ask the read already under way', async () => {
	let answer: (value: unknown) => void = () => {};
	get.mockImplementation((path: string) =>
		path === '/library/roots'
			? Promise.resolve({ roots: [] })
			: new Promise((resolve) => (answer = resolve))
	);
	movable.forget();
	const first = movable.ensure();
	let second = false;
	void movable.ensure().then(() => (second = true));
	await Promise.resolve();
	expect(second).toBe(false);
	answer({ folders: [] });
	await first;
	await Promise.resolve();
	expect(second).toBe(true);
});
