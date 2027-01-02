import { beforeEach, describe, expect, it, vi } from 'vitest';

import { api } from '$lib/api/client';
import {
	answerShowingOthers,
	confirmSuggestion,
	filedWithoutAsking,
	filingsFromFilenames,
	oddFiles,
	rejectSuggestion,
	sayWhoAFolderIs,
	showingOthers,
	suggestions,
	SUGGESTIONS_PER_PAGE,
	takeBackFolder,
	takeBackUsername
} from './suggestions.svelte';

const get = vi.spyOn(api, 'get');
const post = vi.spyOn(api, 'post');

const ANSWER = { decision_id: 'd1' };

beforeEach(() => {
	get.mockReset().mockResolvedValue(ANSWER);
	post.mockReset().mockResolvedValue(ANSWER);
});

describe('an answer to a suggestion', () => {
	it('says yes to all of it, or leaves out what was unticked', async () => {
		expect(await confirmSuggestion('s/1')).toBe(ANSWER);
		expect(post).toHaveBeenLastCalledWith('/suggestions/s%2F1/confirm', { body: { skip: [] } });
		await confirmSuggestion('s1', ['f1', 'f2']);
		expect(post).toHaveBeenLastCalledWith('/suggestions/s1/confirm', {
			body: { skip: ['f1', 'f2'] }
		});
	});

	it("asks for the rest of a folder's files whose faces do not agree, from where the row stopped", async () => {
		expect(await oddFiles('s/1', 12)).toBe(ANSWER);
		expect(get).toHaveBeenCalledExactlyOnceWith('/suggestions/s%2F1/odd', {
			query: { offset: 12 }
		});
	});

	it('says no, and hands back the record an Undo takes', async () => {
		expect(await rejectSuggestion('s/1')).toBe(ANSWER);
		expect(post).toHaveBeenCalledExactlyOnceWith('/suggestions/s%2F1/reject', {});
	});

	it('says who a folder is, a person unless it is called a site', async () => {
		expect(await sayWhoAFolderIs('f/1', 'Bryn Calloway')).toBe(ANSWER);
		expect(post).toHaveBeenLastCalledWith('/suggestions/folder/f%2F1', {
			body: { name: 'Bryn Calloway', kind: 'person' }
		});
		await sayWhoAFolderIs('f1', 'Northlight Media', 'site');
		expect(post).toHaveBeenLastCalledWith('/suggestions/folder/f1', {
			body: { name: 'Northlight Media', kind: 'site' }
		});
	});

	it('takes back one folder from one person', async () => {
		expect(await takeBackFolder('f/1', 'p/1')).toBe(ANSWER);
		expect(post).toHaveBeenCalledExactlyOnceWith('/suggestions/filed/f%2F1/people/p%2F1/undo', {});
	});

	it('takes back everything filed under one username', async () => {
		expect(await takeBackUsername('u/1')).toBe(ANSWER);
		expect(post).toHaveBeenCalledExactlyOnceWith('/suggestions/filenames/u%2F1/undo', {});
	});

	it('lets a refusal through, so a screen never shows an answer that did not land', async () => {
		post.mockRejectedValue(new Error('refused'));
		await expect(confirmSuggestion('s1')).rejects.toThrow('refused');
		await expect(takeBackUsername('u1')).rejects.toThrow('refused');
	});
});

describe('what there is to answer', () => {
	it('is asked for from the first page unless another is named', async () => {
		await suggestions();
		expect(get).toHaveBeenLastCalledWith('/suggestions', {
			query: { limit: String(SUGGESTIONS_PER_PAGE), offset: '0' }
		});
		await suggestions({ limit: 10, offset: 20 });
		expect(get).toHaveBeenLastCalledWith('/suggestions', { query: { limit: '10', offset: '20' } });
	});

	it('lists the folders filed without asking', async () => {
		const filed = [{ folder_id: 'f1' }];
		get.mockResolvedValue({ filed });
		expect(await filedWithoutAsking()).toBe(filed);
		expect(get).toHaveBeenCalledExactlyOnceWith('/suggestions/filed');
	});

	it('lists what filenames said, a page of accounts at a time with how many there are', async () => {
		const groups = [{ username_id: 'u1' }];
		get.mockResolvedValue({ groups, total: 41, offset: 20 });
		expect(await filingsFromFilenames({ limit: 20, offset: 20 })).toEqual({
			groups,
			total: 41,
			offset: 20
		});
		expect(get).toHaveBeenCalledExactlyOnceWith('/suggestions/filenames', {
			query: { limit: '20', offset: '20' }
		});
	});
});

describe('a folder named after somebody that shows others', () => {
	it('lists the People it is asked about', async () => {
		const people = [{ person_id: 'p1' }];
		get.mockResolvedValue({ people } as never);

		expect(await showingOthers()).toBe(people);
		expect(get).toHaveBeenCalledExactlyOnceWith('/suggestions/showing-others');
	});

	it('takes the answer for one folder or for every one', async () => {
		expect(await answerShowingOthers('p/1', 'yes', 'f1')).toBe(ANSWER);
		expect(post).toHaveBeenLastCalledWith('/suggestions/showing-others/p%2F1', {
			body: { answer: 'yes', folder_id: 'f1' }
		});
		await answerShowingOthers('p1', 'no', null);
		expect(post).toHaveBeenLastCalledWith('/suggestions/showing-others/p1', {
			body: { answer: 'no', folder_id: null }
		});
	});
});
