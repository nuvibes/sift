import { afterEach, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { folderFor, LIBRARY_STEPS } from './download-folder';

afterEach(() => {
	vi.restoreAllMocks();
});

it('makes the folders missing below a library folder on the server, each inside the last', async () => {
	vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
		if (path === '/library/roots') return { roots: [{ id: 'r1', path: 'D:\\library' }] } as never;
		return {
			folders: [{ id: 'f1', root_id: 'r1', parent_id: null, name: 'library' }]
		} as never;
	});
	const post = vi
		.spyOn(api, 'post')
		.mockResolvedValueOnce({ id: 'f2' } as never)
		.mockResolvedValueOnce({ id: 'f3' } as never);

	await expect(folderFor('D:\\library\\marram\\thrift', LIBRARY_STEPS)).resolves.toBe('f3');

	expect(post.mock.calls).toEqual([
		['/library/folders/placed', { body: { parent_id: 'f1', name: 'marram' } }],
		['/library/folders/placed', { body: { parent_id: 'f2', name: 'thrift' } }]
	]);
});
