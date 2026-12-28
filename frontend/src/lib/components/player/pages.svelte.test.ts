/* The pages a finger drags: where the file is carried, how a turn ends, what covers the stage, and
 * the two ways across. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';

import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { motion } from '$lib/shell/motion.svelte';
import { Pages } from './pages.svelte';

const viewer = {
	id: () => 'b',
	beside: vi.fn(() => ({ previous: 'a' as string | null, next: 'c' as string | null })),
	step: vi.fn(),
	carried: vi.fn(),
	pulled: vi.fn(),
	close: vi.fn(),
	info: vi.fn()
};
const carried = vi.fn(async (_way: string) => true);
const step = vi.fn();
const openInfo = vi.fn();
let pages: Pages;

beforeEach(() => {
	vi.useFakeTimers();
	vi.clearAllMocks();
	viewer.beside.mockReturnValue({ previous: 'a', next: 'c' });
	viewer.step.mockReturnValue(step);
	viewer.carried.mockReturnValue(carried);
	viewer.info.mockReturnValue(openInfo);
	carried.mockResolvedValue(true);
	motion.preference = 'full';
	phoneWidth.yes = true;
	pages = new Pages(viewer);
});
afterEach(() => {
	vi.useRealTimers();
	phoneWidth.yes = false;
	Object.defineProperty(document, 'fullscreenElement', { configurable: true, value: null });
});

const follow = (x: number, y: number) => pages.targets(false).follow(x, y);
const land = (way: Parameters<ReturnType<Pages['targets']>['land']>[0]) =>
	pages.targets(false).land(way);
const landed = () => vi.runAllTimersAsync();
const filled = () =>
	Object.defineProperty(document, 'fullscreenElement', {
		configurable: true,
		value: document.body
	});

it('carries the file with the finger, and eases it back to rest', async () => {
	expect(pages.carry).toBeNull();
	follow(0, -80);
	expect(pages.carry).toBe('translate(0px, -80px)');
	expect(pages.glide).toBeNull();

	land(null);
	expect(pages.carry).toBe('translate(0px, 0px)');
	expect(pages.glide).toContain('transform');
	await landed();
	expect(pages.carry).toBeNull();
	expect(pages.glide).toBeNull();
});

it('is taken from the way back by a finger', async () => {
	follow(0, 90);
	land(null);
	follow(0, -20);
	await landed();
	expect(pages.carry).toBe('translate(0px, -20px)');
});

it.each([
	['next', 'c', '-100%'],
	['previous', 'a', '100%']
] as const)('turns a whole page to the %s, which then covers the stage', async (way, to, down) => {
	land(way);
	expect(pages.targets(false).live).toBe(false);
	expect(pages.carry).toBe(`translate(0px, ${down})`);
	await landed();

	expect(carried).toHaveBeenCalledExactlyOnceWith(way);
	expect(step).not.toHaveBeenCalled();
	expect(pages.targets(false).live).toBe(true);
	expect(pages.carry).toBeNull();
	expect(pages.drawn().map((page) => `${page.place} ${page.id}`)).toEqual([
		`here ${to}`,
		way === 'next' ? 'previous a' : 'next c'
	]);

	pages.uncover();
	expect(pages.drawn()).toEqual([
		{ id: 'a', place: 'previous' },
		{ id: 'c', place: 'next' }
	]);
});

it.each([
	['there was no file', async () => false],
	['the step failed', () => Promise.reject(new Error('offline'))]
])('takes the page off again where %s, hearing no finger until then', async (_why, refused) => {
	carried.mockImplementation(() => {
		expect(pages.targets(false).live).toBe(false);
		expect(pages.covers('n', 'n')).toBe(true);
		return refused();
	});
	land('next');
	await landed();
	expect(carried).toHaveBeenCalledOnce();
	expect(pages.targets(false).live).toBe(true);
	expect(pages.covers('n', 'n')).toBe(false);
});

it('covers until the file turned to is the one drawn', async () => {
	land('next');
	await landed();
	expect(pages.covers('b', 'b'), 'the file turned from').toBe(false);
	expect(pages.covers('c', 'b'), 'the file still drawn').toBe(false);
	expect(pages.covers('c', 'c')).toBe(true);
});

it('stops where it is when the viewer goes', async () => {
	land('next');
	pages.stop();
	await landed();
	expect(pages.targets(false).live).toBe(true);
	expect(carried).not.toHaveBeenCalled();
});

it('takes the whole viewer to the right, and lets go of it early', () => {
	follow(70, 0);
	expect(viewer.pulled).toHaveBeenLastCalledWith(70);
	expect(pages.carry).toBeNull();
	land(null);
	expect(viewer.pulled).toHaveBeenLastCalledWith(0);
	land('close');
	expect(viewer.close).toHaveBeenCalledOnce();
});

it('leans to the left, and opens what is known about the file', () => {
	follow(-30, 0);
	expect(viewer.pulled).toHaveBeenLastCalledWith(0);
	expect(pages.carry).toBe('translate(-30px, 0px)');
	land('info');
	expect(openInfo).toHaveBeenCalledOnce();
	expect(pages.carry).toBe('translate(0px, 0px)');
});

it('moves the picture, and has no sheet to open, on a filled screen', () => {
	filled();
	expect(pages.targets(false).info).toBe(false);
	follow(70, 0);
	expect(viewer.pulled).toHaveBeenLastCalledWith(0);
	expect(pages.carry).toBe('translate(70px, 0px)');
	land('info');
	expect(openInfo).not.toHaveBeenCalled();
});

it('says what there is each way, and hears nothing in a wide window or while magnified', () => {
	expect(pages.targets(false)).toMatchObject({
		live: true,
		next: true,
		previous: true,
		info: true
	});
	viewer.step.mockReturnValue(undefined);
	viewer.info.mockReturnValue(undefined);
	expect(pages.targets(false)).toMatchObject({ next: false, previous: false, info: false });
	expect(pages.targets(true).live).toBe(false);
	phoneWidth.yes = false;
	expect(pages.targets(false).live).toBe(false);
});

it('only steps under reduced motion, and where nothing takes a carried file', () => {
	motion.preference = 'reduce';
	follow(0, -90);
	expect(pages.carry).toBeNull();
	land('next');
	motion.preference = 'full';
	viewer.carried.mockReturnValue(undefined);
	land('previous');
	expect(step).toHaveBeenCalledTimes(2);
	expect(carried).not.toHaveBeenCalled();
});
