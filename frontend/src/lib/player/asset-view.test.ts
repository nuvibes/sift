import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const pushState = vi.fn();
const replaceState = vi.fn();
vi.mock('$lib/player/playback', () => ({ planFor: async () => ({}) }));
vi.mock('$app/navigation', () => ({
	pushState: (...args: unknown[]) => pushState(...args),
	replaceState: (...args: unknown[]) => replaceState(...args)
}));

const pageState: { direct?: boolean } = {};
const behind: { route: string | null; url: URL; params: Record<string, string> } = {
	route: '/browse',
	url: new URL('http://sift.test/browse'),
	params: {}
};
vi.mock('$app/state', () => ({
	page: {
		get state() {
			return pageState;
		},
		get route() {
			return { id: behind.route };
		},
		get url() {
			return behind.url;
		},
		get params() {
			return behind.params;
		}
	}
}));

import {
	canStepBack,
	canStepForward,
	enterAsset,
	forgetAsset,
	neighboursOf,
	nextPlayableAfter,
	NAMES_ITS_THING,
	OPENED_FROM,
	OPENS_NO_FILE,
	openAsset,
	panelPlace,
	placeInList,
	playOn,
	playOnAfter,
	runGoesOn,
	showAsset,
	showStranger,
	stepAwayFrom,
	toggleShuffle,
	type Continues,
	stepBack,
	stepForward,
	type RunOrder
} from './asset-view';
import { run } from './run.svelte';
import { dwell } from './dwell.svelte';

const CLIP = (id: string) => ({ id, runs: true });
const PHOTO = (id: string) => ({ id, runs: false });

describe('stepping through what was on screen', () => {
	beforeEach(() => {
		openAsset('b', [CLIP('a'), CLIP('b'), PHOTO('c'), CLIP('d')]);
	});

	it('gives the immediate neighbours, whatever they are', () => {
		expect(neighboursOf('b')).toEqual({ previous: 'a', next: 'c' });
	});

	it('ends at the ends', () => {
		expect(neighboursOf('a').previous).toBeNull();
		expect(neighboursOf('d').next).toBeNull();
	});

	it('knows nothing about an asset that was not in the list', () => {
		expect(neighboursOf('zzz')).toEqual({ previous: null, next: null });
		expect(nextPlayableAfter('zzz')).toBeNull();
	});
});

describe('playing through, which is a different question', () => {
	it('steps over a still to the next thing that plays', () => {
		openAsset('b', [CLIP('a'), CLIP('b'), PHOTO('c'), CLIP('d')]);

		expect(nextPlayableAfter('b')).toBe('d');
	});

	it('steps over a whole run of them', () => {
		openAsset('a', [CLIP('a'), PHOTO('b'), PHOTO('c'), PHOTO('d'), CLIP('e')]);

		expect(nextPlayableAfter('a')).toBe('e');
	});

	it('stops when everything left is a still', () => {
		openAsset('a', [CLIP('a'), PHOTO('b'), PHOTO('c')]);

		expect(nextPlayableAfter('a')).toBeNull();
	});

	it('agrees with the buttons when there is nothing in the way', () => {
		openAsset('a', [CLIP('a'), CLIP('b')]);

		expect(nextPlayableAfter('a')).toBe('b');
		expect(neighboursOf('a').next).toBe('b');
	});

	it('never goes backwards to find something playable', () => {
		openAsset('c', [CLIP('a'), CLIP('b'), PHOTO('c')]);

		expect(nextPlayableAfter('c')).toBeNull();
	});
});

describe('an address landed on cold', () => {
	beforeEach(() => {
		pushState.mockClear();
		replaceState.mockClear();
		delete pageState.direct;
	});

	it('opens the viewer with nothing behind it, and says so', () => {
		enterAsset('m1');

		expect(replaceState).toHaveBeenCalledWith('', { asset: 'm1', at: undefined, direct: true });
	});

	it('keeps a moment it was given, so a face opens at the second it was found at', () => {
		enterAsset('m1', 42_000);

		expect(replaceState).toHaveBeenCalledWith('', { asset: 'm1', at: 42_000, direct: true });
	});

	it('replaces rather than pushes, so one Back leaves the way it would from any first page', () => {
		enterAsset('m1');

		expect(pushState).not.toHaveBeenCalled();
	});

	it('is NOT cold when the address was followed from a screen inside the app', () => {
		enterAsset('m1', undefined, undefined, { cold: false });

		expect(replaceState).toHaveBeenCalledWith('', {
			asset: 'm1',
			at: undefined,
			until: undefined,
			direct: false
		});
	});

	it('carries that forward when somebody steps to the next file', () => {
		pageState.direct = true;
		showAsset('m2');

		expect(replaceState).toHaveBeenCalledWith('/asset/m2', { asset: 'm2', direct: true });
	});

	it('and does not invent it for a file opened from a grid', () => {
		showAsset('m2');

		expect(replaceState).toHaveBeenCalledWith('/asset/m2', { asset: 'm2', direct: undefined });
	});
});

function pagedList(pages: Record<number, ReturnType<typeof CLIP>[]>, total: number) {
	const asked: number[] = [];
	return {
		asked,
		reader: {
			from: 0,
			total,
			shuffles: false,
			async fetch(offset: number) {
				asked.push(offset);
				return pages[offset] ?? [];
			}
		}
	};
}

describe('a run that reaches past the loaded page', () => {
	it('walks into the next block rather than stopping at the end of the page', async () => {
		const { reader, asked } = pagedList({ 2: [CLIP('c'), CLIP('d')] }, 4);
		openAsset('b', [CLIP('a'), CLIP('b')], undefined, undefined, reader);

		expect(nextPlayableAfter('b')).toBeNull();
		expect(await playOnAfter('b')).toBe('c');
		expect(asked).toEqual([2]);
	});

	it('keeps asking while the blocks that come back hold nothing that plays', async () => {
		const { reader } = pagedList({ 1: [PHOTO('b'), PHOTO('c')], 3: [PHOTO('d'), CLIP('e')] }, 5);
		openAsset('a', [CLIP('a')], undefined, undefined, reader);

		expect(await playOnAfter('a')).toBe('e');
	});

	it('reads on from the end of the page when a file from Randomize was shown on the way', async () => {
		const { reader, asked } = pagedList({ 2: [CLIP('c'), CLIP('d')] }, 4);
		openAsset('b', [CLIP('a'), CLIP('b')], undefined, undefined, reader);
		showStranger('z', 'b', true);

		expect(await playOnAfter('z')).toBe('c');
		expect(asked).toEqual([2]);
	});

	it('still reaches the last file of the list after Randomize, before it starts again', async () => {
		const { reader } = pagedList({ 2: [CLIP('c')] }, 3);
		openAsset('b', [CLIP('a'), CLIP('b')], undefined, undefined, reader);
		showStranger('z', 'b', true);

		expect(await playOnAfter('z')).toBe('c');
		expect(await playOnAfter('c')).toBe('a');
	});

	it('shuffles in the file past the page after Randomize', async () => {
		const orders: (RunOrder | undefined)[] = [];
		openAsset('b', [CLIP('a'), CLIP('b')], undefined, undefined, {
			from: 0,
			total: 3,
			shuffles: true,
			async fetch(offset, _limit, order) {
				orders.push(order);
				return [CLIP('c'), CLIP('a'), CLIP('b')].slice(offset);
			}
		});
		showStranger('z', 'b', true);
		run.shuffle = true;

		expect(await stepForward('b')).toBe('c');
		expect(orders).toEqual([{ seed: expect.any(Number) }]);
		run.shuffle = false;
	});

	it('reads one file earlier once a file of the page is deleted, and not for one from Randomize', async () => {
		const { reader, asked } = pagedList({ 1: [CLIP('c')] }, 3);
		openAsset('b', [CLIP('a'), CLIP('b')], undefined, undefined, reader);
		showStranger('z', 'b', true);
		forgetAsset('z');
		forgetAsset('a');

		expect(await playOnAfter('b')).toBe('c');
		expect(asked).toEqual([1]);
	});

	it('comes to the end where the rest of the list is files already shown', async () => {
		const { reader, asked } = pagedList({ 2: [CLIP('z')] }, 3);
		openAsset('b', [CLIP('a'), CLIP('b')], undefined, undefined, reader);
		showStranger('z', 'b', true);

		expect(await playOnAfter('z')).toBe('a');
		expect(asked).toEqual([2]);
	});

	it('shares one read between two that ask at once, and skips nothing after it', async () => {
		const { reader, asked } = pagedList({ 1: [CLIP('b')], 2: [CLIP('c')] }, 3);
		openAsset('a', [CLIP('a')], undefined, undefined, reader);

		expect(await Promise.all([playOnAfter('a'), playOnAfter('a')])).toEqual(['b', 'b']);
		expect(await playOnAfter('b')).toBe('c');
		expect(asked).toEqual([1, 2]);
	});

	it('drops a block that lands after another list was opened', async () => {
		let land = (_block: ReturnType<typeof CLIP>[]) => {};
		const slow = pagedList({}, 2).reader;
		slow.fetch = () => new Promise((done) => (land = done));
		openAsset('a', [CLIP('a')], undefined, undefined, slow);
		const late = playOnAfter('a');
		openAsset('p', [CLIP('p')]);

		land([CLIP('b')]);
		await late;

		expect(neighboursOf('p')).toEqual({ previous: null, next: null });
	});

	it('wraps to the beginning at the TRUE end of the list, not at the end of a page', async () => {
		const { reader } = pagedList({ 2: [CLIP('c')] }, 3);
		openAsset('b', [CLIP('a'), CLIP('b')], undefined, undefined, reader);

		expect(await playOnAfter('b')).toBe('c');
		expect(await playOnAfter('c')).toBe('a');
	});

	it('does not wrap onto the file that just finished while something else plays', async () => {
		openAsset('b', [PHOTO('a'), CLIP('b'), CLIP('c')]);
		expect(await playOnAfter('c')).toBe('b');
	});

	it('repeats the only thing that plays rather than stopping dead', async () => {
		openAsset('a', [CLIP('a'), PHOTO('b')]);
		expect(await playOnAfter('a')).toBe('a');
	});

	it('stops when nothing in the whole list plays', async () => {
		openAsset('a', [PHOTO('a'), PHOTO('b')]);
		expect(await playOnAfter('a')).toBeNull();
		expect(runGoesOn('a')).toBe(false);
	});

	it('goes on through photographs when the account asked for them to be held', () => {
		openAsset('a', [PHOTO('a'), PHOTO('b')]);

		expect(runGoesOn('a', { pictures: true })).toBe(true);
		openAsset('a', [PHOTO('a')]);
		expect(runGoesOn('a', { pictures: true })).toBe(false);
	});

	it('says a run goes on while there is more of the list, before any request', () => {
		const { reader, asked } = pagedList({}, 900);
		openAsset('b', [PHOTO('a'), CLIP('b')], undefined, undefined, reader);

		expect(runGoesOn('b')).toBe(true);
		expect(asked).toEqual([]);
	});

	it('says a run stops at the end of a list it has all of', () => {
		openAsset('b', [PHOTO('a'), CLIP('b')], undefined, undefined, {
			from: 0,
			total: 2,
			shuffles: false,
			fetch: async () => []
		});
		expect(runGoesOn('b')).toBe(false);
	});

	it('answers from what is held for a list that cannot be extended', async () => {
		openAsset('a', [CLIP('a'), CLIP('b')]);
		expect(await playOnAfter('a')).toBe('b');
		expect(runGoesOn('a')).toBe(true);
	});

	it('does not hand back a file it is already holding', async () => {
		const { reader } = pagedList({ 2: [CLIP('a'), CLIP('c')] }, 3);
		openAsset('b', [CLIP('a'), CLIP('b')], undefined, undefined, reader);

		expect(await playOnAfter('b')).toBe('c');
	});

	it('is not stopped by a request that fails', async () => {
		const reader = {
			from: 0,
			total: 9,
			shuffles: false,
			fetch: async () => {
				throw new Error('offline');
			}
		};
		openAsset('b', [CLIP('a'), CLIP('b')], undefined, undefined, reader);

		expect(await playOnAfter('b')).toBe('a');
	});
});

describe('Shuffle', () => {
	const FIVE = () => ['a', 'b', 'c', 'd', 'e'].map(CLIP);

	beforeEach(() => {
		run.shuffle = true;
		run.reset();
	});

	afterEach(() => {
		run.shuffle = false;
		run.reset();
		vi.restoreAllMocks();
	});

	async function nextTimes(from: string, times: number): Promise<string[]> {
		const landed: string[] = [];
		let at = from;
		for (let press = 0; press < times; press += 1) {
			const to = await stepForward(at);
			expect(to, `Next had nowhere to go on press ${press + 1}`).not.toBeNull();
			at = to as string;
			landed.push(at);
		}
		return landed;
	}

	it('plays nothing twice until everything has played', async () => {
		openAsset('a', FIVE());

		const landed = await nextTimes('a', 4);

		expect(new Set(landed).size).toBe(4);
		expect([...landed].sort()).toEqual(['b', 'c', 'd', 'e']);
		expect(await stepForward(landed[3])).toBe('a');
	});

	it('walks the shuffled list once under Stop at the end, and stops where it runs out', async () => {
		dwell.repeats('once');
		try {
			openAsset('a', FIVE());
			expect(run.movesOnAfter('once')).toBe(true);
			const landed: string[] = [];
			let at = 'a';
			for (let step = 0; step < 4; step += 1) {
				const to = await playOn(at, { wraps: !dwell.stopsAtTheEnd });
				expect(to, `the run stopped early, on step ${step + 1}`).not.toBeNull();
				at = to as string;
				landed.push(at);
			}
			expect([...landed].sort()).toEqual(['b', 'c', 'd', 'e']);
			expect(await playOn(at, { wraps: !dwell.stopsAtTheEnd })).toBeNull();

			dwell.repeats('loop_all');
			expect(await playOn(at, { wraps: !dwell.stopsAtTheEnd })).toBe('a');
		} finally {
			dwell.repeats(undefined);
		}
	});

	it('goes Back to the file just watched, not to its neighbour in the list', async () => {
		openAsset('a', FIVE());
		const [first, second, third] = await nextTimes('a', 3);

		expect(stepBack(third)).toBe(second);
		expect(stepBack(second)).toBe(first);
		expect(await stepForward(first)).toBe(second);
	});

	it('goes Back from the first shuffled file to the file it started on', async () => {
		openAsset('c', FIVE());
		const [first] = await nextTimes('c', 1);

		expect(canStepBack(first)).toBe(true);
		expect(stepBack(first)).toBe('c');
		expect(canStepBack('c')).toBe(false);
		expect(stepBack('c')).toBeNull();
	});

	it('offers Back whenever the walk can step back, and only then', async () => {
		openAsset('a', FIVE());
		expect(canStepBack('a')).toBe(false);
		expect(canStepForward('a')).toBe(true);

		const [first] = await nextTimes('a', 1);
		expect(canStepBack(first)).toBe(true);
	});

	it('shuffles what it holds when the list cannot be read any further', async () => {
		openAsset('b', [CLIP('a'), CLIP('b'), CLIP('c')]);

		const landed = await nextTimes('b', 2);

		expect([...landed].sort()).toEqual(['a', 'c']);
		expect(await stepForward(landed[1])).toBe('b');
	});

	it("walks past what is held in the server's seeded order, one seed for the whole run", async () => {
		const all = Array.from({ length: 130 }, (_unused, at) => CLIP(`f${at}`));
		const arranged = [...all].reverse();
		const asked: { offset: number; seed: number | undefined }[] = [];
		const reader = {
			from: 0,
			total: all.length,
			shuffles: true,
			async fetch(offset: number, limit: number, order?: RunOrder) {
				asked.push({ offset, seed: order?.seed });
				return arranged.slice(offset, offset + limit);
			}
		};
		openAsset('f1', all.slice(0, 3), undefined, undefined, reader);

		const landed = await nextTimes('f1', 129);

		expect(new Set(landed).size).toBe(129);
		expect(landed).not.toContain('f1');
		expect(landed.slice(0, 2)).toEqual(['f129', 'f128']);
		expect(asked.map((one) => one.offset)).toEqual([0, 60, 120]);
		expect(new Set(asked.map((one) => one.seed)).size).toBe(1);
		expect(asked[0].seed).toEqual(expect.any(Number));
		expect(await stepForward(landed[128])).toBe('f1');
	});

	it('reads a list its server cannot shuffle whole, and shuffles that', async () => {
		const { reader, asked } = pagedList(
			{ 0: [CLIP('a'), CLIP('b')], 2: [CLIP('c'), CLIP('d')] },
			4
		);
		openAsset('a', [CLIP('a'), CLIP('b')], undefined, undefined, reader);

		const landed = await nextTimes('a', 3);

		expect([...landed].sort()).toEqual(['b', 'c', 'd']);
		expect(asked).toEqual([0, 2]);
	});

	it('plays through on the same order Next walks, stepping over stills', async () => {
		openAsset('a', [CLIP('a'), PHOTO('p'), CLIP('b'), PHOTO('q'), CLIP('c')]);

		const one = await playOn('a');
		const two = await playOn(one as string);

		expect(new Set([one, two])).toEqual(new Set(['b', 'c']));
		expect(stepBack(two as string)).toBe(one);
		expect(stepBack(one as string)).toBe('a');
	});

	it('does not land Back on a still the run stepped over', async () => {
		vi.spyOn(Math, 'random').mockReturnValue(0);
		openAsset('a', [CLIP('a'), PHOTO('p'), PHOTO('q'), CLIP('b')]);

		expect(await playOn('a')).toBe('b');
		expect(stepBack('b')).toBe('a');
	});

	it('takes a file reached by Randomize as a detour, and Back returns from it', async () => {
		openAsset('a', FIVE());
		const [first, second] = await nextTimes('a', 2);
		expect(stepBack(second)).toBe(first);

		showStranger('z', first, true);

		expect(canStepBack('z')).toBe(true);
		expect(stepBack('z')).toBe(first);
		expect(await stepForward(first)).toBe(second);
	});

	it('steps on through the walk when the open file is deleted, and never back onto it', async () => {
		openAsset('a', FIVE());
		const [first, second] = await nextTimes('a', 2);

		const to = await stepAwayFrom(second);

		expect(to).not.toBeNull();
		expect([first, second, 'a']).not.toContain(to);
		expect(stepBack(to as string)).toBe(first);
	});

	it("goes back to the list's own order when Shuffle is turned off", async () => {
		openAsset('b', FIVE());
		await nextTimes('b', 2);

		run.toggle();

		expect(run.shuffle).toBe(false);
		expect(await stepForward('b')).toBe('c');
		expect(stepBack('b')).toBe('a');
	});

	describe('turned off on a file read from beyond the page', () => {
		function reader(located: number | null) {
			const inOrder = Array.from({ length: 100 }, (_, at) =>
				CLIP(at === 50 ? 'x' : at === 49 ? 'w' : at === 51 ? 'z' : `n${at}`)
			);
			const asked: number[] = [];
			const more: Continues = {
				from: 0,
				total: 100,
				shuffles: true,
				async fetch(offset, limit, order) {
					if (order !== undefined) return offset === 0 ? [CLIP('x'), CLIP('y')] : [];
					asked.push(offset);
					return inOrder.slice(offset, offset + limit);
				},
				locate: async () => located
			};
			return { more, asked };
		}

		it('keeps Next and Back immediately, and then walks from where the file really sits', async () => {
			const { more, asked } = reader(50);
			openAsset('a', [CLIP('a'), CLIP('b')], undefined, undefined, more);
			expect(await stepForward('a')).toBe('x');

			toggleShuffle('x');

			expect(run.shuffle).toBe(false);
			expect(canStepForward('x')).toBe(true);
			expect(canStepBack('x')).toBe(true);
			for (let turn = 0; turn < 6; turn++) await Promise.resolve();
			expect(asked).toEqual([20]);
			expect(neighboursOf('x')).toEqual({ previous: 'w', next: 'z' });
		});

		it('leaves it after the file the walk began on when the list cannot say where it is', async () => {
			const { more } = reader(null);
			openAsset('a', [CLIP('a'), CLIP('b')], undefined, undefined, more);
			expect(await stepForward('a')).toBe('x');

			toggleShuffle('x');
			for (let turn = 0; turn < 6; turn++) await Promise.resolve();

			expect(neighboursOf('x')).toEqual({ previous: 'a', next: 'b' });
		});
	});

	it('starts a fresh order for a new list', async () => {
		openAsset('a', FIVE());
		await nextTimes('a', 1);
		const walked = run.walk;

		openAsset('a', FIVE());

		expect(run.walk).toBeNull();
		await nextTimes('a', 1);
		expect(run.walk).not.toBe(walked);
	});
});

describe('a file reached by Randomize', () => {
	beforeEach(() => {
		openAsset('b', [CLIP('a'), CLIP('b'), PHOTO('c')]);
	});

	it('joins the list just after the file it was jumped from', () => {
		showStranger('z', 'b', true);
		expect(neighboursOf('z')).toEqual({ previous: 'b', next: 'c' });
		expect(neighboursOf('b').next).toBe('z');
	});

	it('moves nothing when it was already in the list', () => {
		showStranger('c', 'b', false);
		expect(neighboursOf('b').next).toBe('c');
		expect(neighboursOf('c')).toEqual({ previous: 'b', next: null });
	});

	it('goes first when nothing was being watched', () => {
		showStranger('z', null, true);
		expect(neighboursOf('z')).toEqual({ previous: null, next: 'a' });
	});
});

describe('a file deleted while it was open', () => {
	beforeEach(() => {
		openAsset('b', [CLIP('a'), CLIP('b'), PHOTO('c')]);
	});

	it('comes out of the list, so stepping back does not land on it', () => {
		forgetAsset('b');

		expect(neighboursOf('b')).toEqual({ previous: null, next: null });
		expect(neighboursOf('a')).toEqual({ previous: null, next: 'c' });
		expect(neighboursOf('c')).toEqual({ previous: 'a', next: null });
	});

	it('leaves the list alone for a file that was never in it', () => {
		forgetAsset('z');

		expect(neighboursOf('b')).toEqual({ previous: 'a', next: 'c' });
	});
});

describe('which one of the list a file is', () => {
	const beyond = (more: Partial<Continues> = {}): Continues => ({
		from: 256,
		total: 2522,
		shuffles: true,
		fetch: async () => [],
		...more
	});
	const opened = (more: Continues | null = beyond()) =>
		openAsset('b', [PHOTO('a'), PHOTO('b'), CLIP('c')], undefined, undefined, more);

	it('counts from the start of the whole list, not of the page', () => {
		opened();
		expect(placeInList('a')).toEqual({ at: 257, of: 2522 });
		expect(placeInList('c')).toEqual({ at: 259, of: 2522 });
	});

	it('is not said without a list, for a file not in it, or under Shuffle', () => {
		opened(null);
		expect(placeInList('b')).toBeNull();
		opened();
		expect(placeInList('z')).toBeNull();
		run.shuffle = true;
		expect(placeInList('b')).toBeNull();
		run.shuffle = false;
	});

	it('gives a file from Randomize no place, and counts past it', () => {
		opened();
		showStranger('far', 'b', false);
		expect(placeInList('far')).toBeNull();
		expect(placeInList('c')).toEqual({ at: 259, of: 2522 });
		forgetAsset('far');
		expect(placeInList('c')).toEqual({ at: 259, of: 2522 });
	});

	it('is one fewer once a file of the list is deleted', () => {
		opened();
		forgetAsset('a');
		expect(placeInList('b')).toEqual({ at: 257, of: 2521 });
	});

	it('is found again when Shuffle goes off on a file from beyond the page', async () => {
		opened(
			beyond({
				locate: async () => 900,
				fetch: async (offset) => [PHOTO(`at-${offset}`), PHOTO('deep')]
			})
		);
		run.shuffle = true;
		toggleShuffle('deep');
		expect(placeInList('deep'), 'before the list has answered').toBeNull();
		await vi.waitFor(() => expect(placeInList('deep')).toEqual({ at: 872, of: 2522 }));
	});
});

describe('where a panel was opened from, for the sittings it reports', () => {
	beforeEach(() => {
		behind.route = '/browse';
		behind.url = new URL('http://sift.test/browse');
		behind.params = {};
	});

	const PERSON = '01HX0000000000000000000901';

	it('names the screen behind it, and the one thing that screen is about', () => {
		behind.route = '/people/[id]';
		behind.url = new URL(`http://sift.test/people/${PERSON}`);
		behind.params = { id: PERSON };
		openAsset('b', [CLIP('a'), CLIP('b')]);

		expect(panelPlace('b')).toMatchObject({
			screen: 'panel',
			opened_from: 'person',
			opened_from_id: PERSON,
			loop: null
		});
	});

	it('names no thing where the address does not carry an id', () => {
		behind.route = '/tags/[id]';
		behind.params = { id: 'not-an-id' };
		openAsset('b', [CLIP('b')]);

		expect(panelPlace('b')).toMatchObject({ opened_from: 'tag', opened_from_id: null });
	});

	it('calls the library with words typed into it a search, and keeps the words', () => {
		behind.url = new URL('http://sift.test/browse?q=beach');
		openAsset('b', [CLIP('b')]);

		expect(panelPlace('b')).toMatchObject({ opened_from: 'search', searched: 'beach' });
	});

	it('calls the library narrowed to one folder that folder', () => {
		behind.url = new URL(`http://sift.test/browse?in=${PERSON}`);
		openAsset('b', [CLIP('b')]);

		expect(panelPlace('b')).toMatchObject({ opened_from: 'folder', opened_from_id: PERSON });
	});

	it('calls a file opened on Insights opened from Insights, not other', () => {
		behind.route = '/insights';
		openAsset('b', [CLIP('b')]);

		expect(panelPlace('b').opened_from).toBe('insights');
	});

	it('names the thing for every screen about one thing, so a new one cannot forget', () => {
		const NOT_A_THING = new Set(['link', 'organize', 'insights']);
		for (const [route, word] of Object.entries(OPENED_FROM)) {
			const aboutOne = /\[id\]$/.test(route);
			if (aboutOne) expect(NAMES_ITS_THING.has(word) || NOT_A_THING.has(word), route).toBe(true);
			if (NAMES_ITS_THING.has(word)) expect(aboutOne, route).toBe(true);
		}
		for (const word of NAMES_ITS_THING) {
			const route = Object.keys(OPENED_FROM).find((one) => OPENED_FROM[one] === word);
			behind.route = route ?? null;
			behind.params = { id: PERSON };
			expect(panelPlace('b').opened_from_id, word).toBe(PERSON);
		}
	});

	it('calls an address arrived at a link, and a screen this list does not name other', () => {
		behind.route = '/asset/[id]';
		enterAsset('b');
		expect(panelPlace('b').opened_from).toBe('link');

		behind.route = '/settings/[[section]]';
		expect(panelPlace('b').opened_from).toBe('other');
	});

	it('names the Loop only for the file it is a stretch of', () => {
		behind.route = '/loops';
		openAsset('b', [CLIP('b'), CLIP('c')], 1_000, 4_000, null, 'the-loop');

		expect(panelPlace('b')).toMatchObject({ opened_from: 'loops', loop: 'the-loop' });
		expect(panelPlace('c')).toMatchObject({ opened_from: 'loops', loop: null });
	});

	it('forgets the Loop when an address is arrived at instead', () => {
		openAsset('b', [CLIP('b')], 1_000, 4_000, null, 'the-loop');
		enterAsset('b');

		expect(panelPlace('b').loop).toBeNull();
	});

	const GALLERY = '/design';
	const inGallery = (route: string) => route === GALLERY || route.startsWith(`${GALLERY}/`);
	const screens = Object.keys(import.meta.glob('/src/routes/**/+page.svelte')).map(
		(file) => file.replace('/src/routes', '').replace(/\/\+page\.svelte$/, '') || '/'
	);

	function unnamedAndGone(gallery: boolean): { unnamed: string[]; gone: string[] } {
		const routes = screens.filter((route) => inGallery(route) === gallery);
		const named = [...Object.keys(OPENED_FROM), ...OPENS_NO_FILE].filter(
			(route) => inGallery(route) === gallery
		);
		return {
			unnamed: routes.filter((route) => !named.includes(route)),
			gone: named.filter((route) => !routes.includes(route))
		};
	}

	it('knows every screen: each is named, or declared to show no file of its own', () => {
		expect(unnamedAndGone(false)).toEqual({ unnamed: [], gone: [] });
		expect(Object.keys(OPENED_FROM).filter((route) => OPENS_NO_FILE.includes(route))).toEqual([]);
	});

	it.skipIf(!screens.includes(GALLERY))(
		'knows the gallery screens too, where the gallery is in the tree',
		() => {
			expect(unnamedAndGone(true)).toEqual({ unnamed: [], gone: [] });
		}
	);
});
