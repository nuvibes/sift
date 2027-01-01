import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { DEFAULT_RAIL_ORDER, RAIL_DIVIDER } from './nav';

const KEY = 'sift.rail.collapsed';
const ORDER = 'sift.rail.order';
const HIDDEN = 'sift.rail.hidden';
const ACCOUNT = 'sift.rail.account';

const remote = vi.hoisted(() => ({
	state: {} as Record<string, string>,
	saved: [] as Record<string, string | null>[],
	get: vi.fn(),
	put: vi.fn()
}));

vi.mock('$lib/api/client', () => ({
	api: {
		get: (...args: unknown[]) => {
			remote.get(...args);
			return Promise.resolve({ state: remote.state });
		},
		put: (path: string, options: { body: { state: Record<string, string | null> } }) => {
			remote.put(path, options);
			remote.saved.push(options.body.state);
			return Promise.resolve(undefined);
		}
	}
}));

async function load() {
	vi.resetModules();
	return (await import('./rail-state.svelte')).rail;
}

async function loadFor(account: string) {
	const rail = await load();
	await rail.hydrate(account);
	return rail;
}

beforeEach(() => {
	localStorage.clear();
	remote.state = {};
	remote.saved = [];
	remote.get.mockClear();
	remote.put.mockClear();
});

afterEach(() => {
	vi.restoreAllMocks();
	localStorage.clear();
});

describe('what a browser starts with', () => {
	it('is the full rail, when it has never been told otherwise', async () => {
		const rail = await load();

		expect(rail.collapsed).toBe(false);
	});

	it('and the narrow one, when it was left narrow', async () => {
		localStorage.setItem(KEY, '1');

		const rail = await load();

		expect(rail.collapsed).toBe(true);
	});

	it('reading anything else in there as "not collapsed" rather than as an error', async () => {
		localStorage.setItem(KEY, 'yes please');

		const rail = await load();

		expect(rail.collapsed).toBe(false);
	});
});

describe('pressing the button', () => {
	it('collapses, and writes that down', async () => {
		const rail = await load();

		rail.toggle();

		expect(rail.collapsed).toBe(true);
		expect(localStorage.getItem(KEY)).toBe('1');
	});

	it('expands again, and clears the key rather than storing a "no"', async () => {
		const rail = await load();
		rail.toggle();

		rail.toggle();

		expect(rail.collapsed).toBe(false);
		expect(localStorage.getItem(KEY)).toBeNull();
	});

	it('survives the page being loaded again', async () => {
		const rail = await load();
		rail.toggle();

		const reloaded = await load();

		expect(reloaded.collapsed).toBe(true);
	});
});

describe('a browser that will not store anything', () => {
	it('still opens and shuts, and simply forgets', async () => {
		const rail = await load();
		vi.spyOn(Storage.prototype, 'setItem').mockImplementation(() => {
			throw new Error('quota');
		});

		expect(() => rail.toggle()).not.toThrow();
		expect(rail.collapsed).toBe(true);
	});

	it('and starts expanded when even reading is refused', async () => {
		vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
			throw new Error('blocked');
		});

		const rail = await load();

		expect(rail.collapsed).toBe(false);
	});
});

describe('and whether the labels are on screen at all', () => {
	function withWindowWidth(narrow: boolean): void {
		vi.stubGlobal('matchMedia', (query: string) => ({
			matches: narrow && query.includes('1023px'),
			media: query,
			addEventListener: () => {},
			removeEventListener: () => {}
		}));
	}

	it('says icons-only when the button was pressed, at any width', async () => {
		withWindowWidth(false);
		const rail = await load();

		expect(rail.iconsOnly).toBe(false);

		rail.toggle();

		expect(rail.iconsOnly).toBe(true);
	});

	it('and when the window has no room, whatever the button last said', async () => {
		withWindowWidth(true);
		const rail = await load();

		expect(rail.collapsed).toBe(false);
		expect(rail.iconsOnly).toBe(true);
	});

	it('and follows the window as it is resized', async () => {
		let fire: ((event: { matches: boolean }) => void) | undefined;
		vi.stubGlobal('matchMedia', (query: string) => ({
			matches: false,
			media: query,
			addEventListener: (_name: string, handler: (event: { matches: boolean }) => void) => {
				fire = handler;
			},
			removeEventListener: () => {}
		}));
		const rail = await load();

		expect(rail.iconsOnly).toBe(false);

		fire?.({ matches: true });

		expect(rail.iconsOnly).toBe(true);
	});

	it('and does not throw where there is no matchMedia to ask', async () => {
		vi.stubGlobal('matchMedia', undefined);
		const rail = await load();

		expect(rail.narrow).toBe(false);
		expect(rail.iconsOnly).toBe(false);
	});
});

describe('the arrangement, repaired against the version that is running', () => {
	it('is what Sift ships with, for a browser that has never been told', async () => {
		const rail = await load();

		expect(rail.order).toEqual(DEFAULT_RAIL_ORDER);
		expect(rail.hidden).toEqual([]);
	});

	it('drops a destination this version no longer has', async () => {
		localStorage.setItem(ORDER, `browse,jobs,${RAIL_DIVIDER},settings`);

		const rail = await load();

		expect(rail.order).not.toContain('jobs');
		expect(rail.order).toContain('browse');
	});

	it('puts back a destination this version has and the stored order does not', async () => {
		localStorage.setItem(ORDER, `browse,${RAIL_DIVIDER},settings`);

		const rail = await load();

		for (const id of DEFAULT_RAIL_ORDER) expect(rail.order).toContain(id);
	});

	it('putting it beside what it ships next to, not at the end', async () => {
		localStorage.setItem(ORDER, `browse,people,${RAIL_DIVIDER},settings`);

		const rail = await load();

		expect(rail.order.indexOf('sites')).toBe(rail.order.indexOf('people') + 1);
	});

	it('gives a rail somebody arranged the Songs page between Tags and Loops', async () => {
		const before = ['tags', 'browse', 'people', RAIL_DIVIDER, 'loops', 'settings'];
		localStorage.setItem(ORDER, before.join(','));

		const rail = await load();

		expect(rail.order.indexOf('songs')).toBe(rail.order.indexOf('tags') + 1);
		expect(rail.order.filter((id) => before.includes(id))).toEqual(before);
	});

	it('keeps a repeated entry once, at the first place it appeared', async () => {
		localStorage.setItem(ORDER, `tags,browse,tags,${RAIL_DIVIDER}`);

		const rail = await load();

		expect(rail.order.filter((id) => id === 'tags')).toHaveLength(1);
		expect(rail.order.indexOf('tags')).toBeLessThan(rail.order.indexOf('browse'));
	});

	it('and puts the rule back when it is missing, rather than drawing a rail without one', async () => {
		localStorage.setItem(ORDER, 'browse,collections,settings');

		const rail = await load();

		expect(rail.order.filter((id) => id === RAIL_DIVIDER)).toHaveLength(1);
	});

	it('and keeps only one of it when there are several', async () => {
		localStorage.setItem(ORDER, `browse,${RAIL_DIVIDER},collections,${RAIL_DIVIDER},settings`);

		const rail = await load();

		expect(rail.order.filter((id) => id === RAIL_DIVIDER)).toHaveLength(1);
	});
});

describe('rearranging', () => {
	it('moves a row and writes the whole order down', async () => {
		const rail = await load();

		rail.nudge('people', -1);

		expect(rail.order.slice(0, 2)).toEqual(['people', 'browse']);
		expect(localStorage.getItem(ORDER)).toBe(rail.order.join(','));
	});

	it('lets a row cross the rule, because the rule is a position and not a wall', async () => {
		const rail = await load();
		const rule = rail.order.indexOf(RAIL_DIVIDER);
		const last = rail.order[rule - 1];
		expect(rail.order.indexOf(last)).toBeLessThan(rule);

		rail.nudge(last, 1);

		expect(rail.order.indexOf(last)).toBeGreaterThan(rail.order.indexOf(RAIL_DIVIDER));
	});

	it('does nothing at the ends', async () => {
		const rail = await load();
		const before = [...rail.order];

		rail.nudge('browse', -1);

		expect(rail.order).toEqual(before);
	});

	it('steps over a row that has been put away rather than swapping with it', async () => {
		const rail = await load();
		rail.hide('collections');

		rail.nudge('people', -1);

		expect(rail.order.indexOf('people')).toBeLessThan(rail.order.indexOf('browse'));
	});

	it('refuses to move the rule itself', async () => {
		const rail = await load();
		const before = [...rail.order];

		rail.placeBy(RAIL_DIVIDER, 'browse', 'before');
		rail.placeInRegion(RAIL_DIVIDER, 'below');

		expect(rail.order).toEqual(before);
	});

	it('puts a row where it was dropped rather than one place past it', async () => {
		const rail = await load();

		rail.placeBy('browse', 'sites', 'after');

		const order = rail.order;
		expect(order[order.indexOf('sites') + 1]).toBe('browse');
	});

	it('and the same going the other way', async () => {
		const rail = await load();

		rail.placeBy('tags', 'browse', 'before');

		expect(rail.order[0]).toBe('tags');
	});

	it('drops into the top half and stays in the top half', async () => {
		const rail = await load();

		rail.placeInRegion('browse', 'above');

		expect(rail.order.indexOf('browse')).toBeLessThan(rail.order.indexOf(RAIL_DIVIDER));
	});

	it('and into the bottom half and stays there', async () => {
		const rail = await load();

		rail.placeInRegion('browse', 'below');

		expect(rail.order.indexOf('browse')).toBeGreaterThan(rail.order.indexOf(RAIL_DIVIDER));
		expect(rail.order[rail.order.length - 1]).toBe('browse');
	});

	it('does nothing when a row is put back where it came from', async () => {
		const rail = await load();
		const before = [...rail.order];

		rail.placeBy('browse', 'browse', 'after');

		expect(rail.order).toEqual(before);
		expect(localStorage.getItem(ORDER)).toBeNull();
	});

	it('survives the page being loaded again', async () => {
		const rail = await load();
		rail.nudge('tags', -1);
		const arranged = [...rail.order];

		const reloaded = await load();

		expect(reloaded.order).toEqual(arranged);
	});
});

describe('putting a row away', () => {
	it('takes it off the rail and remembers that', async () => {
		const rail = await load();

		rail.hide('tags');

		expect(rail.shows('tags')).toBe(false);
		expect((await load()).shows('tags')).toBe(false);
	});

	it('refuses Settings, which is the way back', async () => {
		const rail = await load();

		rail.hide('settings');

		expect(rail.shows('settings')).toBe(true);
		expect(localStorage.getItem(HIDDEN)).toBeNull();
	});

	it('ignores a Settings that was written into storage by hand', async () => {
		localStorage.setItem(HIDDEN, 'settings,tags');

		const rail = await load();

		expect(rail.shows('settings')).toBe(true);
		expect(rail.shows('tags')).toBe(false);
	});

	it('and putting it back clears the key rather than storing an empty one', async () => {
		const rail = await load();
		rail.hide('tags');

		rail.show('tags');

		expect(rail.shows('tags')).toBe(true);
		expect(localStorage.getItem(HIDDEN)).toBeNull();
	});
});

describe('reset', () => {
	it('puts back both the order and everything that was put away', async () => {
		const rail = await load();
		rail.nudge('tags', -1);
		rail.hide('favorites');

		rail.reset();

		expect(rail.order).toEqual(DEFAULT_RAIL_ORDER);
		expect(rail.hidden).toEqual([]);
		expect(localStorage.getItem(ORDER)).toBeNull();
		expect(localStorage.getItem(HIDDEN)).toBeNull();
	});
});

describe('the arrangement belongs to the account', () => {
	it('takes up what the account has, over what this browser had', async () => {
		localStorage.setItem(ACCOUNT, 'ada');
		localStorage.setItem(ORDER, `browse,tags,${RAIL_DIVIDER},settings`);
		remote.state = { 'rail.order': `tags,browse,${RAIL_DIVIDER},settings` };

		const rail = await loadFor('ada');

		expect(rail.order.indexOf('tags')).toBeLessThan(rail.order.indexOf('browse'));
	});

	it('and what was put away comes with it', async () => {
		remote.state = { 'rail.hidden': 'tags' };

		const rail = await loadFor('ada');

		expect(rail.shows('tags')).toBe(false);
	});

	it('writing an arrangement to the account as well as to this browser', async () => {
		const rail = await loadFor('ada');

		rail.nudge('people', -1);

		expect(remote.saved.at(-1)?.['rail.order']).toBe(rail.order.join(','));
		expect(localStorage.getItem(ORDER)).toBe(rail.order.join(','));
	});

	it('and clearing it on the account when it is reset, rather than freezing today', async () => {
		const rail = await loadFor('ada');
		rail.nudge('tags', -1);

		rail.reset();

		expect(remote.saved.at(-1)).toEqual({ 'rail.order': null, 'rail.hidden': null });
		expect(localStorage.getItem(ORDER)).toBeNull();
	});
});

describe('a machine two people share', () => {
	it('drops a cached arrangement belonging to somebody else immediately', async () => {
		localStorage.setItem(ACCOUNT, 'ada');
		localStorage.setItem(HIDDEN, 'tags');
		localStorage.setItem(ORDER, `tags,browse,${RAIL_DIVIDER},settings`);

		const rail = await load();
		const hydrating = rail.hydrate('grace');

		expect(rail.order).toEqual(DEFAULT_RAIL_ORDER);
		expect(rail.shows('tags')).toBe(true);
		await hydrating;
	});

	it('and keeps the cache when it is the same account, so nothing jumps', async () => {
		localStorage.setItem(ACCOUNT, 'ada');
		localStorage.setItem(ORDER, `tags,browse,${RAIL_DIVIDER},settings`);
		remote.state = { 'rail.order': `tags,browse,${RAIL_DIVIDER},settings` };

		const rail = await load();
		const hydrating = rail.hydrate('ada');

		expect(rail.order.indexOf('tags')).toBeLessThan(rail.order.indexOf('browse'));
		await hydrating;
	});
});

describe('what a page load must not do to the account', () => {
	it('saves nothing before the account has answered', async () => {
		const rail = await load();

		rail.nudge('tags', -1);

		expect(remote.saved).toEqual([]);
	});

	it('and saves it once the account has answered, because that change was somebody real', async () => {
		const rail = await load();
		rail.nudge('tags', -1);

		await rail.hydrate('ada');

		expect(remote.saved).toHaveLength(1);
		expect(remote.saved[0]['rail.order']).toBe(rail.order.join(','));
	});

	it('and the account does not overwrite a change made while it was in flight', async () => {
		remote.state = { 'rail.order': `browse,${RAIL_DIVIDER},settings` };
		const rail = await load();

		rail.hide('tags');
		await rail.hydrate('ada');

		expect(rail.shows('tags')).toBe(false);
	});
});

describe('when the account cannot be reached', () => {
	it('the rail still works, on what this browser remembers', async () => {
		localStorage.setItem(ACCOUNT, 'ada');
		localStorage.setItem(ORDER, `tags,browse,${RAIL_DIVIDER},settings`);
		const rail = await load();
		remote.get.mockImplementationOnce(() => {
			throw new Error('offline');
		});

		await rail.hydrate('ada');

		expect(rail.order.indexOf('tags')).toBeLessThan(rail.order.indexOf('browse'));
	});
});

describe('the width is the browser', () => {
	it('and is never sent to the account', async () => {
		const rail = await loadFor('ada');

		rail.toggle();

		expect(remote.saved).toEqual([]);
		expect(localStorage.getItem(KEY)).toBe('1');
	});
});

describe('a browser holding an older copy than the account', () => {
	const OLDER = DEFAULT_RAIL_ORDER.filter((id) => id !== 'recent');
	OLDER.splice(OLDER.indexOf('organize'), 0, 'recent');

	async function reload(account: string) {
		const rail = await load();
		rail.release();
		await rail.hydrate(account);
		return rail;
	}

	it('never carries that copy up over the rail the account holds as shipped', async () => {
		localStorage.setItem(ACCOUNT, 'ada');
		localStorage.setItem(ORDER, OLDER.join(','));

		const rail = await reload('ada');

		expect(rail.order).toEqual(DEFAULT_RAIL_ORDER);
		expect(rail.order.at(-1)).toBe('recent');
		expect(remote.saved).toEqual([]);
		expect(localStorage.getItem(ORDER)).toBeNull();
	});

	it('keeps Recently viewed where it was put back, across a reload and a restart', async () => {
		remote.state = { 'rail.order': OLDER.join(',') };
		const rail = await reload('ada');
		expect(rail.order.indexOf('recent')).toBeLessThan(rail.order.indexOf('organize'));

		rail.placeInRegion('recent', 'below');
		expect(rail.order).toEqual(DEFAULT_RAIL_ORDER);
		expect(remote.saved.at(-1)).toEqual({ 'rail.order': null, 'rail.hidden': null });

		remote.state = {};
		localStorage.setItem(ORDER, OLDER.join(','));
		const again = await reload('ada');
		const restarted = await reload('ada');

		expect(again.order).toEqual(DEFAULT_RAIL_ORDER);
		expect(restarted.order).toEqual(DEFAULT_RAIL_ORDER);
		expect(remote.saved).toHaveLength(1);
	});

	it('reads an arrangement written before Music back unchanged, Music beside Tags', async () => {
		const beforeMusic = [...DEFAULT_RAIL_ORDER.filter((id) => id !== 'songs')];
		beforeMusic.splice(beforeMusic.indexOf('browse'), 1);
		beforeMusic.splice(beforeMusic.indexOf('settings'), 0, 'browse');
		remote.state = { 'rail.order': beforeMusic.join(',') };

		const rail = await reload('ada');

		expect(rail.order.indexOf('songs')).toBe(rail.order.indexOf('tags') + 1);
		expect(rail.order.filter((id) => id !== 'songs')).toEqual(beforeMusic);
		expect(rail.order.at(-1)).toBe('recent');
		expect(remote.saved).toEqual([]);
	});

	it('keeps whose the cache is through a sign-out, so it is never mistaken for nobody', async () => {
		localStorage.setItem(ACCOUNT, 'ada');
		const rail = await load();

		rail.release();

		expect(localStorage.getItem(ACCOUNT)).toBe('ada');
	});

	it('replaces a copy with no owner written down by the account, and sends none of it', async () => {
		localStorage.setItem(ORDER, `tags,browse,${RAIL_DIVIDER},settings`);
		localStorage.setItem(HIDDEN, 'favorites');

		const rail = await reload('ada');

		expect(rail.order).toEqual(DEFAULT_RAIL_ORDER);
		expect(rail.shows('favorites')).toBe(true);
		expect(remote.saved).toEqual([]);
	});
});

describe('a landing that changes nothing', () => {
	it('is not a move, however it is spelled', async () => {
		const rail = await load();
		const [first, second] = rail.order;

		expect(rail.wouldMove(first, first, 'after')).toBe(false);
		expect(rail.wouldMove(first, second, 'before')).toBe(false);

		expect(rail.wouldMove(first, second, 'after')).toBe(true);
	});
});
