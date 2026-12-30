import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Selection } from '$lib/components/common/selection.svelte';
import { thing, wordsOf } from '$lib/components/common/toast-pieces';
import {
	actsOn,
	eachFolder,
	enrichFolders,
	hideFoldersWith,
	hidingOrder,
	keepFoldersLocal,
	scanFolders,
	sharedPlace,
	uncovered,
	type PickedAt
} from '$lib/library/folders-picked';

/* Several folders told one thing from `Settings > Folders`: what each press reaches, how many
 * writes go at once, and the one sentence a press earns. */

const shown = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: shown } }));
const post = vi.hoisted(() => vi.fn());
const put = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', async (actual) => ({
	...(await actual<typeof import('$lib/api/client')>()),
	api: { post, put }
}));
vi.mock('$lib/components/swap/swap', () => ({ setKeptFromSwaps: vi.fn() }));

/* Music holds Live; Films stands alone. */
const PARENTS: Record<string, string | null> = { music: null, live: 'music', films: null };
const NAMES: Record<string, string> = { music: 'Music', live: 'Live', films: 'Films' };
const at: PickedAt = {
	parentOf: (id) => PARENTS[id],
	nameOf: (id) => NAMES[id] ?? id,
	placeOf: (id) => ({ rootId: id === 'live' ? 'music-root' : `${id}-root`, top: id !== 'live' })
};

function lastToast(): { message: string; tone?: string } {
	const call = shown.mock.calls.at(-1) ?? [];
	return { message: wordsOf(call[0] ?? ''), ...(call[1] ?? {}) };
}

beforeEach(() => {
	shown.mockReset();
	post.mockReset();
	put.mockReset();
});

describe('a parent picked with its own subfolder', () => {
	it('is scanned once, by the parent, and the subfolder is not asked about again', () => {
		expect(uncovered(['live', 'music', 'films'], at.parentOf)).toEqual(['music', 'films']);
	});

	it('scans each library folder as its own row does, once', async () => {
		post.mockResolvedValue({});
		await scanFolders(['music', 'live', 'films'], at);
		expect(post).toHaveBeenCalledTimes(2);
		expect(post).toHaveBeenCalledWith('/library/roots/music-root/rescan', {
			query: { scan_only: true }
		});
		expect(lastToast().message).toBe('Checking Music and Films for new files');
		// Each folder is a link, in the words around it.
		expect(shown.mock.calls.at(-1)?.[0]).toEqual([
			'Checking ',
			thing('folder', 'music', 'Music'),
			' and ',
			thing('folder', 'films', 'Films'),
			' for new files'
		]);
	});

	it('asks the stash-boxes once per file, through the parent', async () => {
		post.mockResolvedValue({});
		await enrichFolders(['live', 'music'], at);
		expect(post.mock.calls.map((call) => call[1].body.folder)).toEqual(['music']);
	});

	it("still writes each folder's own mark, the subfolder's included", async () => {
		put.mockResolvedValue({});
		await keepFoldersLocal(['music', 'live'], true, at);
		expect(put).toHaveBeenCalledTimes(2);
	});

	it('hides the subfolder before the folder holding it, and brings them back the other way', () => {
		expect(hidingOrder(['music', 'live'], at.parentOf, true)).toEqual(['live', 'music']);
		expect(hidingOrder(['live', 'music'], at.parentOf, false)).toEqual(['music', 'live']);
	});
});

describe('a press where some folders go and some do not', () => {
	it('says in one toast how many went and which did not', async () => {
		put.mockImplementation((path: string) =>
			path.includes('/films/') ? Promise.reject(new Error('no')) : Promise.resolve({})
		);
		await keepFoldersLocal(['music', 'films', 'live'], true, at);
		expect(shown).toHaveBeenCalledTimes(1);
		expect(lastToast().message).toBe(
			"Sift won't ask the stash-boxes about the files in Music and Live. Films couldn't be changed."
		);
		expect(lastToast().tone).toBe('info');
	});

	it('is red only when nothing went', async () => {
		put.mockRejectedValue(new Error('no'));
		await keepFoldersLocal(['music', 'films'], false, at);
		expect(lastToast()).toMatchObject({
			message: "Music and Films couldn't be changed",
			tone: 'error'
		});
	});

	it('hides what it can and names what stayed, for the one toast `setHidden` raises', async () => {
		const write = vi.fn((id: string) =>
			id === 'films' ? Promise.reject(new Error('no')) : Promise.resolve()
		);
		const done = await hideFoldersWith(write, at)(['music', 'films'], true);
		expect(done).toMatchObject({ changed: 1, skipped: 1 });
		expect(done.reason).toBe('Films stayed as it was. Music was hidden.');
	});

	it('says how many files stay hidden, over the folders that were brought back', async () => {
		const write = vi.fn((id: string) =>
			id === 'films' ? Promise.reject(new Error('no')) : Promise.resolve({ still_hidden: 2 })
		);
		const done = await hideFoldersWith(write, at)(['music', 'live', 'films'], false);
		expect(done).toMatchObject({ changed: 2, skipped: 1, still_hidden: 4 });
		expect(done.reason).toBe(
			'Films stayed as it was. Music and Live were unhidden. 4 files that left Music and Live are still in Hidden.'
		);
	});

	it('hands the refusal on when nothing was hidden, for the PIN sentence', async () => {
		const refusal = new Error('locked');
		await expect(hideFoldersWith(() => Promise.reject(refusal), at)(['music'], true)).rejects.toBe(
			refusal
		);
	});
});

describe('how many go together', () => {
	it('never more than asked at once', async () => {
		let running = 0;
		let most = 0;
		const write = async () => {
			running += 1;
			most = Math.max(most, running);
			await Promise.resolve();
			running -= 1;
		};
		const settled = await eachFolder(['1', '2', '3', '4', '5', '6', '7'], write, 3);
		expect(most).toBe(3);
		expect(settled.done).toHaveLength(7);
	});
});

describe("a row's menu", () => {
	it('acts on that row alone when it is not one of those picked', () => {
		const picked = new Selection();
		picked.toggle('music');
		picked.toggle('films');
		expect(actsOn(picked, 'live', ['music', 'live', 'films'])).toEqual(['live']);
		expect(actsOn(picked, 'films', ['music', 'live', 'films'])).toEqual(['music', 'films']);
	});
});

describe('Change location over several library folders', () => {
	it('opens on the one place they all sit in, and is not offered otherwise', () => {
		expect(sharedPlace(['D:\\Media\\Music', 'D:\\Media\\Films'])).toBe('D:\\Media');
		expect(sharedPlace(['D:\\Media\\Music', 'E:\\Films'])).toBeNull();
		expect(sharedPlace(['D:\\Media\\Music', undefined])).toBeNull();
	});
});
