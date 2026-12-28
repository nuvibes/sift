import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';

const seen = new Map<string, string>();
vi.mock('$lib/shell/interface-state.svelte', () => ({
	seenFor: async (tip: string) => seen.get(tip) || null,
	markSeen: (tip: string, occasion: string) => seen.set(tip, occasion)
}));

const { phoneWidth } = await import('$lib/components/common/phone-width.svelte');
const { guide } = await import('./guide.svelte');
const { tourOf } = await import('./tours');
const mode = await import('$lib/swap/mode.svelte');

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
		anchors('swap-tunnel', 'swap-start');
		const tour = tourOf('tour.first_swap') as { on: boolean };
		tour.on = false;
		try {
			await guide.offer('tour.first_swap');
			expect(guide.step).toBeNull();
		} finally {
			tour.on = true;
		}
	});

	it('walks the first swap over its tunnel and Start', async () => {
		anchors('swap-tunnel', 'swap-start');
		await guide.offer('tour.first_swap');
		expect(guide.step?.at).toBe('swap-tunnel');
		guide.next();
		expect(guide.step?.at).toBe('swap-start');
	});

	it('brings swap mode up when the first swap is started again', () => {
		const { swapMode } = mode;
		swapMode.leave();
		guide.again('tour.first_swap');
		expect(swapMode.on, 'Start again left nothing on screen to walk').toBe(true);
		swapMode.leave();
	});
});

describe('a tour on a phone', () => {
	const hide = (name: string) => {
		const control = document.querySelector<HTMLElement>(`[data-tip="${name}"]`)!;
		control.checkVisibility = () => false;
	};

	afterEach(() => {
		phoneWidth.yes = false;
	});

	it('passes over a control the phone keeps on the page and never draws', async () => {
		phoneWidth.yes = true;
		anchors('add', 'rail-settings', 'search', 'filter');
		hide('rail-settings');
		await guide.offer('tour.first_run');
		expect(guide.count).toBe(3);
		guide.next();
		expect(guide.step?.at).toBe('search');
	});

	it('shows a guest no step about pointing at a tile', async () => {
		phoneWidth.yes = true;
		anchors('search', 'filter', 'preview');
		hide('preview');
		await guide.offer('tour.guest');
		expect(guide.count).toBe(2);
	});

	it('keeps a step over a hidden control on a wide window', async () => {
		anchors('add', 'rail-settings');
		hide('rail-settings');
		await guide.offer('tour.first_run');
		expect(guide.count).toBe(2);
	});
});
