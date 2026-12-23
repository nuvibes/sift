// SPDX-License-Identifier: AGPL-3.0-or-later
/* The folders a file can be moved to, in the order they are offered. */
import { afterEach, expect, it, vi } from 'vitest';
import { movable } from './movable.svelte';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/api/client')>()),
	api: { get }
}));

afterEach(() => {
	get.mockReset();
	movable.forget();
});

it('lists them by where they are, each after the name of the library folder it is in', async () => {
	const folder = (id: string, root_id: string, rel_path: string, name: string) => ({
		...{ id, root_id, rel_path, name, parent_id: null, writable: true }
	});
	const answers: Record<string, unknown> = {
		'/library/roots': {
			roots: [
				{ id: 'r1', name: 'harbour' },
				{ id: 'r2', name: 'beach' }
			]
		},
		'/library/folders': {
			folders: [
				folder('f1', 'r1', 'dunes', 'dunes'),
				folder('f2', 'r1', '', 'harbour'),
				folder('f3', 'r2', 'wren/dunes', 'dunes')
			]
		}
	};
	get.mockImplementation(async (path: string) => answers[path]);
	await movable.ensure();
	expect(movable.folders.map((one) => [one.id, one.path])).toEqual([
		['f3', 'beach/wren/dunes'],
		['f2', 'harbour'],
		['f1', 'harbour/dunes']
	]);
	expect(movable.possible).toBe(true);
});
