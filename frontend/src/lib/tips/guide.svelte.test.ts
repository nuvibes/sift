import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const seen = new Map<string, string>();
vi.mock('$lib/shell/interface-state.svelte', () => ({
	seenFor: async (tip: string) => seen.get(tip) || null,
	markSeen: (tip: string, occasion: string) => seen.set(tip, occasion)
}));

const { guide } = await import('./guide.svelte');
const { tourOf } = await import('./tours');

function anchors(...names: string[]) {
	for (const name of names) {
		const one = document.createElement('button');
		one.dataset.tip = name;
		document.body.append(one);
	}
}

beforeEach(() => {
	seen.clear();
	guide.end();
	seen.clear();
});

afterEach(() => {
	document.body.innerHTML = '';
});

describe('a tour', () => {
	it('is walked once per User and never offered again once it ends', async () => {
		anchors('add', 'rail-settings', 'search', 'filter');
		await guide.offer('tour.first_run');
		expect(guide.step?.at).toBe('add');
		guide.end();
		expect(seen.get('tour.first_run')).toBe('seen');

		await guide.offer('tour.first_run');
		expect(guide.step, 'shown a second time').toBeNull();
	});

	it('walks Next and Back, and ends marked at Done', async () => {
		anchors('search', 'filter', 'preview');
		await guide.offer('tour.guest');
		guide.next();
		expect(guide.step?.at).toBe('filter');
		guide.back();
		expect(guide.step?.at).toBe('search');
		guide.next();
		guide.next();
		guide.next();
		expect(guide.step).toBeNull();
		expect(seen.get('tour.guest')).toBe('seen');
	});

	it('passes over a step whose control is not on the screen', async () => {
		anchors('search', 'preview');
		await guide.offer('tour.guest');
		expect(guide.count).toBe(2);
		guide.next();
		expect(guide.step?.at).toBe('preview');
	});

	it('ends unmarked when none of its controls is here, so it is offered where they are', async () => {
		await guide.offer('tour.guest');
		expect(guide.step).toBeNull();
		expect(seen.has('tour.guest')).toBe(false);
	});

	it('is offered again once started again from Get to know Sift', async () => {
		anchors('search', 'filter', 'preview');
		seen.set('tour.guest', 'seen');
		guide.again('tour.guest');
		await guide.offer('tour.guest');
		expect(guide.step?.at).toBe('search');
	});

	it('is never offered while it is switched off', async () => {
		anchors('swap-mode', 'swap-start');
		expect(tourOf('tour.first_swap').on).toBe(false);
		await guide.offer('tour.first_swap');
		expect(guide.step).toBeNull();
	});
});
