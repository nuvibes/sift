/* The pages a finger drags: where the file is carried, how a turn ends, and what covers the stage. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { Pages } from './pages.svelte';

const BESIDE = { previous: 'a', next: 'c' };
const TO_C = { from: 'b', to: 'c', width: 400 };
const step = vi.fn(async () => true);
let pages: Pages;

beforeEach(() => {
	vi.useFakeTimers();
	pages = new Pages();
});
afterEach(() => vi.useRealTimers());

it('carries the file with the finger, and eases it back to rest', async () => {
	expect(pages.carry).toBeNull();
	pages.follow(-80, 0);
	expect(pages.carry).toBe('translate(-80px, 0px)');
	expect(pages.gliding).toBe(false);

	const back = pages.back();
	expect(pages.carry).toBe('translate(0px, 0px)');
	expect(pages.gliding).toBe(true);
	vi.runAllTimers();
	await back;
	expect(pages.carry).toBeNull();
	expect(pages.gliding).toBe(false);
});

it('is taken from the way back by a finger', () => {
	pages.follow(0, 90);
	void pages.back();
	pages.follow(-20, 0);
	vi.runAllTimers();
	expect(pages.carry).toBe('translate(-20px, 0px)');
});

it.each([
	['next', 'c', '-400px'],
	['previous', 'a', '400px']
] as const)('turns to the %s page, which then covers the stage', async (way, to, across) => {
	const turned = pages.turn(way, { from: 'b', to, width: 400 }, step);
	expect(pages.turning).toBe(true);
	expect(pages.carry).toBe(`translate(${across}, 0px)`);
	vi.runAllTimers();
	await turned;

	expect(pages.turning).toBe(false);
	expect(pages.carry).toBeNull();
	expect(pages.covers('n', 'n')).toBe(true);
	expect(pages.drawn({ previous: null, next: null })).toEqual([{ id: to, place: 'here' }]);

	pages.uncover();
	expect(pages.covers('n', 'n')).toBe(false);
	expect(pages.drawn(BESIDE)).toEqual([
		{ id: 'a', place: 'previous' },
		{ id: 'c', place: 'next' }
	]);
});

it.each([
	['there was no file', async () => false],
	['the step failed', () => Promise.reject(new Error('offline'))]
])('takes the page off again where %s, hearing no finger until then', async (_why, refused) => {
	const turned = pages.turn('next', TO_C, () => {
		expect(pages.turning).toBe(true);
		expect(pages.covers('n', 'n')).toBe(true);
		return refused();
	});
	vi.runAllTimers();
	await turned;
	expect(pages.turning).toBe(false);
	expect(pages.covers('n', 'n')).toBe(false);
});

it('covers until the file turned to is the one drawn', async () => {
	const turned = pages.turn('next', TO_C, step);
	vi.runAllTimers();
	await turned;
	expect(pages.covers('b', 'b'), 'the file turned from').toBe(false);
	expect(pages.covers('c', 'b'), 'the file still drawn').toBe(false);
	expect(pages.covers('c', 'c')).toBe(true);
});

it('draws a page once, where it covers', async () => {
	const turned = pages.turn('next', TO_C, step);
	vi.runAllTimers();
	await turned;
	expect(pages.drawn(BESIDE)).toEqual([
		{ id: 'c', place: 'here' },
		{ id: 'a', place: 'previous' }
	]);
});

it('stops where it is when the viewer goes', () => {
	void pages.turn('next', TO_C, step);
	pages.stop();
	vi.runAllTimers();
	expect(pages.turning).toBe(false);
	expect(pages.covers('n', 'n')).toBe(false);
});
