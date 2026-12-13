/* A file of facial fingerprints: what taking one in and building one send to the server. */

import { afterEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { exportPack, importPack } from './fingerprint-packs';

afterEach(() => {
	vi.restoreAllMocks();
});

describe('a fingerprint pack', () => {
	it('is taken in as the chosen file, in a form', async () => {
		const answer = { people: 2, faces: 9 };
		const post = vi.spyOn(api, 'post').mockResolvedValue(answer as never);
		const file = new File(['pack'], 'faces.siftpack');

		expect(await importPack(file)).toBe(answer);
		const [path, { body }] = post.mock.calls[0] as unknown as [string, { body: FormData }];
		expect(path).toBe('/faces/packs/import');
		expect((body.get('file') as File).name).toBe('faces.siftpack');
	});

	it('is built from nobody chosen and without pictures unless asked', async () => {
		const blob = new Blob(['pack']);
		const build = vi.spyOn(api, 'postForFile').mockResolvedValue(blob);

		expect(await exportPack('Everyone')).toBe(blob);
		expect(build).toHaveBeenCalledWith('/faces/packs/export', {
			name: 'Everyone',
			person_ids: [],
			entry_ids: [],
			include_pictures: false
		});
	});

	it('carries the People, the waiting entries and the pictures it was asked for', async () => {
		const build = vi.spyOn(api, 'postForFile').mockResolvedValue(new Blob([]));

		await exportPack('Two', { personIds: ['p1'], entryIds: ['e1'], includePictures: true });
		expect(build).toHaveBeenCalledWith('/faces/packs/export', {
			name: 'Two',
			person_ids: ['p1'],
			entry_ids: ['e1'],
			include_pictures: true
		});
	});
});
