import { beforeEach, describe, expect, it, vi } from 'vitest';
import { Tidy } from './tidy.svelte';

/* The tidy-up half of Maintenance. */

const get = vi.fn();
const post = vi.fn();

vi.mock('$lib/api/client', () => ({
	api: {
		get: (path: string, options?: unknown) =>
			options === undefined ? get(path) : get(path, options),
		post: (path: string) => post(path)
	},
	ApiError: class extends Error {
		detail?: string;
	}
}));

function leftovers(
	count: number | null,
	name = 'stranded-assets',
	surveyed_at: number | null = null
) {
	return {
		name,
		title: 'Files missing from every folder',
		detail: 'why',
		lost: 'what goes',
		noun: 'file',
		nouns: 'files',
		count,
		frees_bytes: null,
		surveyed_at,
		stale: false,
		places: [],
		running: false,
		listed: false,
		job: null
	};
}

beforeEach(() => {
	get.mockReset();
	post.mockReset();
});

describe('the files a row counts', () => {
	const file = (id: string) => ({ kind: 'asset', id, name: `${id}.mp4` });
	const row = (over: object = {}) => ({ ...leftovers(4, 'gone-files'), listed: true, ...over });

	it('reads a page at a time from where the last one ended, and counts what it may not name', async () => {
		get
			.mockResolvedValueOnce({ files: [file('a'), file('b')], next: 'b', unlisted: 1 })
			.mockResolvedValueOnce({ files: [file('d')], next: null, unlisted: 0 });
		const view = new Tidy();
		await view.list(row());
		expect(get).toHaveBeenLastCalledWith('/tidy/gone-files/files', { query: {} });
		expect(view.listing?.first).toHaveLength(2);

		expect(await view.moreFiles()).toEqual([file('d')]);
		expect(get).toHaveBeenLastCalledWith('/tidy/gone-files/files', { query: { after: 'b' } });
		expect(view.listing).toMatchObject({ read: 3, unlisted: 1, next: null });
		// Every page is read: nothing more is asked.
		expect(await view.moreFiles()).toEqual([]);
		expect(get).toHaveBeenCalledTimes(2);
	});

	it('keeps that no file is named until Hidden is unlocked', async () => {
		get.mockResolvedValueOnce({ files: [], next: null, unlisted: 0, needs_unlock: true });
		const view = new Tidy();
		await view.list(row());
		expect(view.listing).toMatchObject({ first: [], needsUnlock: true, failed: false });
	});

	it('asks for nothing where the files cannot be named, and says when a read failed', async () => {
		const view = new Tidy();
		await view.list(row({ listed: false }));
		expect(get).not.toHaveBeenCalled();
		expect(view.listing).toBeNull();

		get.mockRejectedValueOnce(new Error('gone'));
		await view.list(row());
		expect(view.listing).toMatchObject({ failed: true, first: [] });
	});
});

describe('what has built up', () => {
	it('lists every kind, with the ones needing work first', async () => {
		/* Listing only what had built up would make a kind with nothing to remove
		   indistinguishable from one that does not exist: somebody looking for the control that
		   clears a particular thing would find an empty space and could not tell whether they
		   were looking in the wrong place. */
		get.mockResolvedValue({
			leftovers: [leftovers(0, 'settled-failures'), leftovers(3)],
			surveying: false
		});
		const view = new Tidy();

		await view.load();

		expect(view.worthDoing.map((one) => one.name)).toEqual(['stranded-assets', 'settled-failures']);
	});

	it('does not read a count that was never taken as something to do, or as nothing', async () => {
		/* Two of the counts read the disk and arrive as null until a survey has been taken. */
		get.mockResolvedValue({
			leftovers: [leftovers(null, 'leftover-derivatives'), leftovers(0), leftovers(2, 'x', 500)],
			surveying: false
		});
		const view = new Tidy();

		await view.load();

		expect(view.worthDoing.map((one) => one.name)).toEqual([
			'x',
			'leftover-derivatives',
			'stranded-assets'
		]);
		expect(view.unsurveyed).toBe(true);
		expect(view.lastSurveyed).toBe(500);
	});

	it('asks for a survey and reads as counting until the queue says otherwise', async () => {
		get.mockResolvedValue({
			leftovers: [leftovers(null, 'leftover-derivatives')],
			surveying: false
		});
		post.mockResolvedValue({ queued: true });
		const view = new Tidy();
		await view.load();
		expect(view.surveying).toBe(false);
		expect(view.lastSurveyed).toBeNull();

		await view.survey();

		expect(post).toHaveBeenCalledWith('/tidy/survey');
		expect(view.surveying).toBe(true);

		// The queue moved and the screen re-read: the survey is in, and the count with it.
		get.mockResolvedValue({
			leftovers: [leftovers(4, 'leftover-derivatives', 900)],
			surveying: false
		});
		await view.load();
		expect(view.surveying).toBe(false);
		expect(view.lastSurveyed).toBe(900);
		expect(view.unsurveyed).toBe(false);
	});

	it('says what went wrong when a survey is refused, and is not counting', async () => {
		get.mockResolvedValue({ leftovers: [], surveying: false });
		post.mockRejectedValue(new Error('refused'));
		const view = new Tidy();
		await view.load();

		await view.survey();

		expect(view.problem).toBeTruthy();
		expect(view.surveying).toBe(false);
	});

	it('knows the difference between listing everything and having something to do', async () => {
		/* The screen keys its "nothing has built up" sentence off this. */
		get.mockResolvedValue({
			leftovers: [leftovers(0), leftovers(0, 'settled-failures')]
		});
		const view = new Tidy();

		await view.load();

		expect(view.worthDoing).toHaveLength(2);
		expect(view.anythingToDo).toBe(false);
	});

	it('does not read as "nothing to do" when the request failed', async () => {
		get.mockRejectedValue(new Error('down'));
		const view = new Tidy();

		await view.load();

		// The screen keys its wording off this. Set in the failure path too, it would say the
		// library is clean on the strength of a request nobody answered.
		expect(view.loaded).toBe(false);
		expect(view.problem).toBeTruthy();
	});

	it('takes the counts after a run from the server, not from arithmetic', async () => {
		const one = leftovers(3);
		get.mockResolvedValue({ leftovers: [one] });
		// Removing rows strands the files they named, so a second entry GROWS while the first
		// empties.
		post.mockResolvedValue({
			removed: 3,
			leftovers: [leftovers(0), { ...leftovers(9, 'leftover-derivatives') }]
		});
		const view = new Tidy();
		await view.load();

		await view.run(one);

		expect(post).toHaveBeenCalledWith('/tidy/stranded-assets');
		// The emptied one is still listed, and now last.
		expect(view.worthDoing.map((entry) => entry.count)).toEqual([9, 0]);
		expect(view.lastRun).toEqual({
			title: one.title,
			removed: 3,
			noun: one.noun,
			nouns: one.nouns
		});
	});

	it('says what went wrong and changes nothing when a run is refused', async () => {
		const one = leftovers(3);
		get.mockResolvedValue({ leftovers: [one] });
		post.mockRejectedValue(new Error('refused'));
		const view = new Tidy();
		await view.load();

		await view.run(one);

		expect(view.problem).toBeTruthy();
		expect(view.worthDoing).toHaveLength(1);
		expect(view.lastRun).toBeNull();
	});
});

/* Bringing the hover clips up to the shape that is set. */
describe('the hover clips', () => {
	it('counts the files whose clip is a different shape', async () => {
		get.mockImplementation((path: string) =>
			path === '/jobs/rebuild-previews'
				? Promise.resolve({ total: 47 })
				: Promise.resolve({ leftovers: [], total: 0 })
		);
		const tidy = new Tidy();

		await tidy.load();

		expect(tidy.restyleable).toBe(47);
	});

	it('leaves the count unknown when it cannot be read', async () => {
		get.mockImplementation((path: string) =>
			path === '/jobs/rebuild-previews'
				? Promise.reject(new Error('no'))
				: Promise.resolve({ leftovers: [], total: 0 })
		);
		const tidy = new Tidy();

		await tidy.load();

		// Unknown rather than zero. Zero would disable the button while claiming the library is up
		// to date, which is a statement nobody made.
		expect(tidy.restyleable).toBeNull();
	});

	it('says so once a rebuild has been accepted', async () => {
		post.mockResolvedValue({ total: 3, queued: 1 });
		const tidy = new Tidy();

		expect(await tidy.rebuildPreviews()).toBeUndefined();

		expect(post).toHaveBeenCalledWith('/jobs/rebuild-previews');
		expect(tidy.restyling).toBe(true);
	});

	it('reports a refusal rather than claiming it started', async () => {
		post.mockRejectedValue(new Error('nope'));
		const tidy = new Tidy();

		expect(await tidy.rebuildPreviews()).toBeTruthy();
		expect(tidy.restyling).toBe(false);
	});

	it('is not busy once a refusal has been reported', async () => {
		post.mockRejectedValue(new Error('nope'));
		const tidy = new Tidy();

		await tidy.rebuildPreviews();

		// A screen left busy after a failure is one where every other button stays disabled for the
		// rest of the visit, with nothing saying why.
		expect(tidy.busy).toBe(false);
	});
});

describe('a tidying a task carries out', () => {
	it('says nothing was deleted yet, and reads as under way from what the server answers', async () => {
		get.mockResolvedValue({ leftovers: [leftovers(3, 'gone-files')], surveying: false });
		const view = new Tidy();
		await view.load();
		post.mockResolvedValue({
			removed: 0,
			queued: true,
			leftovers: [{ ...leftovers(3, 'gone-files'), running: true }],
			surveying: false
		});

		await view.run(view.leftovers[0]!);

		expect(post).toHaveBeenCalledWith('/tidy/gone-files');
		expect(view.lastRun).toBeNull();
		expect(view.leftovers[0]?.running).toBe(true);
	});
});

describe('a Cleanup task under way, and once it ends', () => {
	const SECOND = 1000;
	function job(state: string, progress: number, note: string | null, updated_at = 1) {
		return { id: 'j1', state, progress, note, updated_at };
	}
	async function following(...pages: unknown[]) {
		get.mockImplementation(async (path: string) => {
			if (path === '/tidy') {
				return {
					leftovers: [{ ...leftovers(3, 'gone-files'), job: 'clear_gone_files' }],
					surveying: false
				};
			}
			return { jobs: pages.length > 1 ? pages.shift() : pages[0] };
		});
		const view = new Tidy();
		await view.load();
		// Opening the pane asks after the task by itself.
		await vi.waitFor(() => expect(view.runs['gone-files']).toBeDefined());
		return view;
	}

	it('draws the task found under way when the pane opens, with its count', async () => {
		const view = await following([job('running', 0.25, 'Looked at 250 of 1,000 entries.')]);
		await view.follow();
		expect(get).toHaveBeenCalledWith('/jobs', { query: { type: 'clear_gone_files', limit: 50 } });
		expect(view.runs['gone-files']).toMatchObject({
			fraction: 0.25,
			note: 'Looked at 250 of 1,000 entries.',
			timeLeft: 'Calculating'
		});
		expect(view.following).toBe(true);
	});

	it("says Time left only once it has watched a pace, then in Activity's words", async () => {
		const view = await following(
			[job('running', 0.1, null)],
			[job('running', 0.11, null)],
			[job('running', 0.3, null)]
		);
		// The pane opening saw it first, at 0.1 of the way.
		const start = Date.now();
		let now = start + 5 * SECOND;
		await view.follow(() => now);
		// A second of work is a guess, not a pace.
		expect(view.runs['gone-files']?.timeLeft).toBe('Calculating');
		now = start + 40 * SECOND;
		await view.follow(() => now);
		// 0.2 of the work in 40 seconds leaves 0.7 of it: about 140 seconds, said as a range.
		expect(view.runs['gone-files']?.timeLeft).toMatch(/left$/);
		expect(view.runs['gone-files']?.timeLeft).not.toBe('Calculating');
	});

	it('says what the last run deleted and kept once it ends, and stops asking', async () => {
		const note = 'Deleted 3 entries. Kept 1: its folder did not answer.';
		const view = await following([job('done', 1, note)]);
		await view.follow();
		expect(view.runs['gone-files']).toMatchObject({ note, timeLeft: null });
		expect(view.following).toBe(false);
	});
});
