/* Files handed to the Theater in order: which cell takes which, and which a cell leaves out. */

import { afterEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import { dealt, listedPage, MOST_HANDED, playsAs } from './listed';
import { handedFiles } from './plays';

afterEach(() => {
	vi.restoreAllMocks();
});

describe('dealing a handed list', () => {
	it('gives cell k the k-th file and every C-th after it, in order', () => {
		const ids = ['a', 'b', 'c', 'd', 'e', 'f', 'g'];
		expect(dealt(ids, 0, 3)).toEqual(['a', 'd', 'g']);
		expect(dealt(ids, 1, 3)).toEqual(['b', 'e']);
		expect(dealt(ids, 2, 3)).toEqual(['c', 'f']);
	});

	it('gives a cell the list does not reach nothing', () => {
		expect(dealt(['a'], 1, 2)).toEqual([]);
	});

	it('deals no more than a selection can hold', () => {
		const ids = Array.from({ length: MOST_HANDED + 5 }, (_, at) => String(at));
		expect(dealt(ids, 0, 1)).toHaveLength(MOST_HANDED);
		expect(MOST_HANDED).toBe(1000);
	});
});

describe('what a cell plays of it', () => {
	it('leaves pictures out under Video and GIF, and takes everything under Everything', () => {
		expect(playsAs('video_gif', 'video')).toBe(true);
		expect(playsAs('video_gif', 'gif')).toBe(true);
		expect(playsAs('video_gif', 'image')).toBe(false);
		expect(playsAs('all', 'image')).toBe(true);
	});

	it('asks for each file by itself, and drops one the account may not see', async () => {
		const asked: string[] = [];
		vi.spyOn(api, 'get').mockImplementation(async (path: string) => {
			asked.push(path);
			if (path === '/assets/hidden') throw new Error('not found');
			return { id: path.replace('/assets/', ''), media_type: 'video' };
		});

		const page = await listedPage(handedFiles(['a', 'hidden', 'b']), 0, 'video_gif');

		expect(asked).toEqual(['/assets/a', '/assets/hidden', '/assets/b']);
		expect(page.items.map((one) => one.file.id)).toEqual(['a', 'b']);
		expect(page.read, 'the files read, not the files kept, move the list on').toBe(3);
	});
});
