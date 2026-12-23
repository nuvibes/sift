/* Opening a file from a link or the corner, and the list it is stepped through when Shuffle is off. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const pushState = vi.hoisted(() => vi.fn());
vi.mock('$app/navigation', () => ({ pushState, replaceState: vi.fn(), goto: vi.fn() }));
vi.mock('$lib/player/playback', () => ({ planFor: async () => ({}) }));
vi.mock('$app/state', () => ({
	page: {
		state: {},
		route: { id: '/browse' },
		url: new URL('http://localhost/browse'),
		params: {}
	},
	navigating: { to: null }
}));

import {
	neighboursOf,
	openAsset,
	openAssetInstead,
	reopenAsset,
	stepAwayFrom,
	stepForward,
	toggleShuffle,
	type Continues
} from './asset-view';
import { run } from './run.svelte';

const clip = (id: string) => ({ id, runs: true });
const three = () => [clip('a'), clip('b'), clip('c')];

function shuffled(yes: boolean): void {
	if (run.shuffle !== yes) run.toggle();
}

beforeEach(() => {
	pushState.mockReset();
	localStorage.clear();
	shuffled(false);
});

afterEach(() => {
	shuffled(false);
	run.reset();
	localStorage.clear();
});

async function settle(): Promise<void> {
	for (let turn = 0; turn < 8; turn += 1) await Promise.resolve();
}

describe('a press on a link to a file', () => {
	const press = (more: MouseEventInit = {}) =>
		new MouseEvent('click', { button: 0, cancelable: true, ...more });

	it('opens the file over the screen it is on, with the files beside it to step through', () => {
		const event = press();
		openAssetInstead(event, 'b', three());
		expect(event.defaultPrevented, 'the page behind it was left').toBe(true);
		expect(pushState).toHaveBeenCalledExactlyOnceWith('/asset/b', {
			asset: 'b',
			at: undefined,
			until: undefined
		});
		expect(neighboursOf('b')).toEqual({ previous: 'a', next: 'c' });
	});

	it('opens it with nothing to step to where the link stands alone', () => {
		openAssetInstead(press(), 'b');
		expect(neighboursOf('b')).toEqual({ previous: null, next: null });
	});

	it.each<[string, MouseEventInit]>([
		['the middle button', { button: 1 }],
		['Ctrl', { ctrlKey: true }],
		['Shift', { shiftKey: true }],
		['Alt', { altKey: true }],
		['the command key', { metaKey: true }]
	])('is left to the browser with %s', (_, how) => {
		const event = press(how);
		openAssetInstead(event, 'b', three());
		expect(event.defaultPrevented).toBe(false);
		expect(pushState).not.toHaveBeenCalled();
	});

	it('is nothing where something else has answered it', () => {
		const event = press();
		event.preventDefault();
		openAssetInstead(event, 'b', three());
		expect(pushState).not.toHaveBeenCalled();
	});
});

describe('a clip handed back by the corner', () => {
	it('opens where it had got to, over the list it came from', () => {
		openAsset('a', three());
		pushState.mockReset();
		reopenAsset('b', 4200);
		expect(pushState).toHaveBeenCalledExactlyOnceWith('/asset/b?t=4200', {
			asset: 'b',
			at: 4200,
			until: undefined
		});
		expect(neighboursOf('b')).toEqual({ previous: 'a', next: 'c' });
	});
});

describe('the open file going away with Shuffle off', () => {
	it.each([
		['the next one', 'b', 'c'],
		['the one before where it was the last', 'c', 'b']
	])('moves on to %s, and out of the list', async (_, gone, lands) => {
		openAsset(gone, three());
		expect(await stepAwayFrom(gone)).toBe(lands);
		expect(neighboursOf(gone)).toEqual({ previous: null, next: null });
	});

	it('goes nowhere when it was the only one', async () => {
		openAsset('a', [clip('a')]);
		expect(await stepAwayFrom('a')).toBeNull();
	});
});

describe('Shuffle turned off on a file the list has to find', () => {
	/** A list of three hundred, two held, whose shuffled order begins with `x`. */
	function list(more: Partial<Continues>): Continues {
		return {
			from: 0,
			total: 300,
			shuffles: true,
			fetch: async (offset, _limit, order) =>
				order !== undefined && offset === 0 ? [clip('x'), clip('y')] : [],
			locate: async () => 50,
			...more
		};
	}

	async function turnOffOnX(more: Partial<Continues>): Promise<void> {
		shuffled(true);
		openAsset('a', [clip('a'), clip('b')], undefined, undefined, list(more));
		expect(await stepForward('a')).toBe('x');
		toggleShuffle('x');
		await settle();
	}

	it('keeps it where the walk left it when the list cannot be asked', async () => {
		await turnOffOnX({ locate: () => Promise.reject(new Error('no answer')) });
		expect(neighboursOf('x')).toEqual({ previous: 'a', next: 'b' });
	});

	it('and when the files around it cannot be read', async () => {
		await turnOffOnX({
			fetch: async (offset, _limit, order) => {
				if (order === undefined) throw new Error('no answer');
				return offset === 0 ? [clip('x'), clip('y')] : [];
			}
		});
		expect(neighboursOf('x')).toEqual({ previous: 'a', next: 'b' });
	});
});
