/* Open in Theater on a wall of Loops: the verb keeps its place and words, and its press hands the
 * Loops themselves. */

import { afterEach, describe, expect, it, vi } from 'vitest';

const navigation = vi.hoisted(() => ({ goto: vi.fn() }));
vi.mock('$app/navigation', () => navigation);
vi.mock('$lib/api/client', () => ({
	api: { get: vi.fn(async () => ({ items: [], total: 0 })), post: vi.fn(async () => ({})) }
}));

import type { Verb } from '$lib/components/common/verbs';
import { handingLoops } from './hand-loops';
import { handedLoops } from './plays';
import { showing } from './wall.svelte';

const theater = vi.fn();
const play = vi.fn();
const VERBS: Verb[] = [
	{ id: 'play', label: 'Play', icon: 'play_arrow', run: play },
	{
		id: 'theater',
		label: 'Open in Theater',
		icon: 'interactive_space',
		group: 'open',
		run: theater
	}
];

afterEach(() => {
	vi.clearAllMocks();
	showing.handed = null;
	showing.drop(false);
});

describe('Open in Theater on a wall of Loops', () => {
	it('hands the picked Loops in order, lets the selection go and opens the Theater', () => {
		const done = vi.fn();
		const hand = vi.spyOn(showing, 'hand').mockImplementation(() => {});
		const verbs = handingLoops(VERBS, () => ['l2', 'l1'], done);

		verbs[1].run?.(['v1']);

		expect(hand).toHaveBeenCalledWith(handedLoops(['l2', 'l1']));
		expect(theater, 'the files were handed too').not.toHaveBeenCalled();
		expect(done).toHaveBeenCalledTimes(1);
		expect(navigation.goto).toHaveBeenCalledWith('/theater');
		hand.mockRestore();
	});

	it('keeps every other verb as it was, and the Theater verb in its place with its words', () => {
		const verbs = handingLoops(
			VERBS,
			() => ['l1'],
			() => {}
		);

		expect(verbs[0]).toBe(VERBS[0]);
		expect(verbs[1]).toMatchObject({ id: 'theater', label: 'Open in Theater', group: 'open' });
	});

	it('does nothing where no Loop can be handed', () => {
		const done = vi.fn();
		const hand = vi.spyOn(showing, 'hand').mockImplementation(() => {});

		handingLoops(VERBS, () => [], done)[1].run?.([]);

		expect(hand).not.toHaveBeenCalled();
		expect(done).not.toHaveBeenCalled();
		expect(navigation.goto).not.toHaveBeenCalled();
		hand.mockRestore();
	});
});
