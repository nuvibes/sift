import { readFileSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/api/client', () => ({
	api: {
		get: vi.fn(async () => ({ items: [], total: 0 })),
		post: vi.fn(async () => ({})),
		put: vi.fn(async () => ({}))
	},
	isMissing: (error: unknown) => (error as { status?: number } | null)?.status === 404
}));

import TheaterWall from './TheaterWall.svelte';
import { FEED_GAP_TOKEN } from '$lib/theater/fit';
import { between } from '$lib/components/player/motion';
import { bezier } from '$lib/shell/motion.svelte';
import { Wall } from '$lib/theater/wall.svelte';
import { LAYOUTS, MOST_CELLS } from '$lib/theater/layouts';
import type { PlaybackPlan } from '$lib/player/playback';
import { stage } from '$lib/components/shell/stage.svelte';
import { wallChrome } from '$lib/theater/chrome.svelte';
import { api } from '$lib/api/client';
import { arrivals, libraryChanges } from '$lib/library/changes.svelte';
import { ASKED_AGAIN_MS } from '$lib/player/out-of-reach.svelte';
import type { Playable } from '$lib/theater/cell.svelte';
import { anchorOf, guide } from '$lib/tips/guide.svelte';
import { tourOf } from '$lib/tips/tours';

let host: HTMLElement;
let running: Record<string, unknown>;

function draw() {
	const wall = new Wall();
	host = document.createElement('div');
	document.body.append(host);
	running = mount(TheaterWall, { target: host, props: { wall, onfullscreen: () => {} } });
	flushSync();
	return wall;
}

const PAGE = new DOMRect(233, 149, 1334, 727);
const SCREEN = new DOMRect(0, 70, 1600, 830);
let standing = PAGE;
let filled = false;
let now = 0;
let frames: FrameRequestCallback[] = [];

function fills(yes: boolean) {
	standing = yes ? SCREEN : PAGE;
	filled = yes;
	stage.filling = yes;
	document.dispatchEvent(new Event('fullscreenchange', { bubbles: true }));
	flushSync();
}

function frameAfter(ms: number) {
	now += ms;
	const due = frames;
	frames = [];
	for (const run of due) run(now);
	flushSync();
}

function wallOf() {
	return host.querySelector('.wall') as HTMLElement;
}

beforeEach(() => {
	stage.filling = false;
	vi.spyOn(HTMLMediaElement.prototype, 'play').mockResolvedValue(undefined);
});

afterEach(() => {
	if (running) void unmount(running);
	host?.remove();
	stage.filling = false;
	vi.restoreAllMocks();
});

function watchTheWall() {
	standing = PAGE;
	filled = false;
	now = 0;
	frames = [];
	vi.spyOn(performance, 'now').mockImplementation(() => now);
	vi.stubGlobal('requestAnimationFrame', (run: FrameRequestCallback) => frames.push(run));
	vi.stubGlobal('cancelAnimationFrame', () => (frames = []));
	vi.stubGlobal(
		'ResizeObserver',
		class {
			observe() {}
			unobserve() {}
			disconnect() {}
		}
	);
	vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
		this: HTMLElement
	) {
		if (this.classList.contains('cell')) return standing;
		return this.classList.contains('wall') ? new DOMRect(0, 0, 1920, 1080) : new DOMRect();
	});
	const closest = Element.prototype.closest;
	vi.spyOn(Element.prototype, 'closest').mockImplementation(function (
		this: Element,
		selector: string
	) {
		if (selector === ':fullscreen') return filled ? document.body : null;
		return closest.call(this, selector);
	});
}

function drawnAt(to: DOMRect) {
	const frame = wallOf();
	if (frame.style.scale === '') return to;
	const [x, y] = frame.style.translate.split(' ').map(parseFloat);
	const [sx, sy] = frame.style.scale.split(' ').map(Number);
	return new DOMRect(to.left + x, to.top + y, to.width * sx, to.height * sy);
}

describe('what the Theater tour points at', () => {
	const steps = tourOf('tour.theater').steps.filter((step) => step.at !== 'filter');

	afterEach(() => guide.end());

	it('is drawn outside the cells and in sight, on a waiting wall', async () => {
		const wall = draw();
		await wall.open();
		flushSync();
		expect(wall.waiting).toBe(true);
		for (const step of steps) {
			const at = anchorOf(step);
			expect(at, step.heading).not.toBeNull();
			expect(at?.closest('.grid'), `${step.heading} rings an empty cell`).toBeNull();
			expect(at?.closest('.quiet'), step.heading).toBeNull();
		}
	});

	it('keeps the bars up while the tour walks a wall already playing', () => {
		draw();
		expect(host.querySelector('.stage-bar.quiet')).not.toBeNull();
		guide.start('tour.theater');
		flushSync();
		expect(host.querySelector('.stage-bar.quiet'), 'the tour rang a hidden bar').toBeNull();
	});

	it("says a cell menu's own words, and no count of cells", () => {
		const said = steps.map((step) => step.sentence).join(' ');
		expect(said).toContain('right-click a cell for more options');
		expect(said).not.toMatch(/\d to \d/);
	});
});

describe('the bar at the least width', () => {
	function drawAt(width: number) {
		vi.stubGlobal(
			'ResizeObserver',
			class {
				observe() {}
				unobserve() {}
				disconnect() {}
			}
		);
		vi.spyOn(Element.prototype, 'clientWidth', 'get').mockImplementation(function (this: Element) {
			return this.classList.contains('grid') ? width : 0;
		});
		draw();
		return wallOf().style.getPropertyValue('--band') !== '0px';
	}

	afterEach(() => vi.unstubAllGlobals());

	it('draws the bar from 536 px, which the cell numbers once kept under 582', () => {
		expect(drawAt(560), 'the bar still kept room for the cell numbers').toBe(true);
	});

	it('draws it at exactly the least width', () => {
		expect(drawAt(536)).toBe(true);
	});

	it('leaves it out a pixel under', () => {
		expect(drawAt(535)).toBe(false);
	});
});

describe('a file deleted elsewhere', () => {
	afterEach(() => unmount(running));

	it('leaves the cell showing it immediately, and a cell whose file is there stays', async () => {
		const wall = draw();
		const [gone, kept] = wall.cells;
		gone.playing = { id: 'file-gone' } as Playable;
		kept.playing = { id: 'file-kept' } as Playable;
		const stepped = vi.spyOn(gone, 'advance').mockResolvedValue();
		const stayed = vi.spyOn(kept, 'advance').mockResolvedValue();
		vi.mocked(api.get).mockImplementation(async (path: string) => {
			if (path === '/assets/file-gone') throw { status: 404 };
			return {};
		});
		libraryChanges.changed();
		flushSync();
		await vi.waitFor(() => expect(stepped).toHaveBeenCalledOnce());
		expect(stayed).not.toHaveBeenCalled();
	});

	it('keeps the grid unseen while the opening draw has cells with no file yet', () => {
		const wall = draw();
		wall.opening = true;
		flushSync();
		const grid = host.querySelector('.grid') as HTMLElement;
		expect(grid.classList.contains('settling')).toBe(true);
		for (const cell of wall.cells)
			cell.coming = { id: `file-${cell.key}`, width: 9, height: 16 } as Playable;
		flushSync();
		expect(grid.classList.contains('settling')).toBe(false);
	});

	it('has a cell that found nothing look again when files arrive', () => {
		const wall = draw();
		const [empty, playing] = wall.cells;
		empty.state = 'nothing_here';
		playing.state = 'ready';
		const looked = vi.spyOn(empty, 'restart').mockResolvedValue();
		const left = vi.spyOn(playing, 'restart').mockResolvedValue();
		arrivals.changed();
		flushSync();
		expect(looked).toHaveBeenCalledOnce();
		expect(left).not.toHaveBeenCalled();
	});
});

it('asks again for a cell whose files are out of reach, and only while it is looked at', () => {
	vi.useFakeTimers();
	const hidden = vi.spyOn(document, 'hidden', 'get').mockReturnValue(false);
	try {
		const wall = draw();
		const looked = vi.spyOn(wall.cells[0], 'lookAgain').mockResolvedValue();
		vi.advanceTimersByTime(ASKED_AGAIN_MS * 2);
		expect(looked).not.toHaveBeenCalled();

		wall.cells[0].unreachable = true;
		flushSync();
		vi.advanceTimersByTime(ASKED_AGAIN_MS * 2);
		expect(looked).toHaveBeenCalledTimes(2);

		hidden.mockReturnValue(true);
		vi.advanceTimersByTime(ASKED_AGAIN_MS);
		expect(looked).toHaveBeenCalledTimes(2);
	} finally {
		vi.useRealTimers();
	}
});

describe('the wall around a change of screen', () => {
	beforeEach(watchTheWall);
	afterEach(() => vi.unstubAllGlobals());

	it('does not move on the first draw', () => {
		draw();
		expect(wallOf().style.translate, 'the wall moved itself into existence').toBe('');
	});

	it('draws its cells where they stood on the frame the screen fills, then eases them in', () => {
		draw();
		fills(true);
		expect(drawnAt(SCREEN), 'the cells jumped to the screen before moving').toEqual(PAGE);
		frameAfter(160);
		const halfway = bezier([0.2, 0, 0, 1])(0.5);
		expect(drawnAt(SCREEN).top).toBeCloseTo(PAGE.top + (SCREEN.top - PAGE.top) * halfway);
		frameAfter(160);
		expect(wallOf().style.translate, 'the movement outlived the bars').toBe('');
	});

	it('goes back on the bars\u2019 leaving curve, the same token', () => {
		draw();
		fills(true);
		frameAfter(320);
		fills(false);
		expect(drawnAt(PAGE)).toEqual(SCREEN);
		frameAfter(160);
		const halfway = bezier([0.4, 0, 1, 1])(0.5);
		expect(drawnAt(PAGE).top).toBeCloseTo(SCREEN.top + (PAGE.top - SCREEN.top) * halfway);
	});

	it('follows where the page puts the cells on each frame, never the box it first saw', () => {
		draw();
		fills(true);
		standing = new DOMRect(0, 0, 1600, 900);
		frameAfter(160);
		const halfway = bezier([0.2, 0, 0, 1])(0.5);
		expect(drawnAt(standing).top).toBeCloseTo(PAGE.top * (1 - halfway));
	});

	it('moves its cells, edge by edge, one way from the first frame to the last', () => {
		const from = new DOMRect(233, 149, 448.9, 798);
		const to = new DOMRect(706.6, 70, 506.8, 901);
		let last = from;
		for (const k of [0, 0.25, 0.5, 0.75, 1]) {
			const { x, y, sx, sy } = between(from, to, k);
			const at = new DOMRect(to.left + x, to.top + y, to.width * sx, to.height * sy);
			if (k === 0) expect(at.top).toBeCloseTo(from.top);
			expect(at.left).toBeGreaterThanOrEqual(last.left);
			expect(at.top).toBeLessThanOrEqual(last.top);
			expect(at.bottom).toBeGreaterThanOrEqual(last.bottom);
			last = at;
		}
		expect(last.top).toBeCloseTo(to.top);
	});
});

describe('what brings the wall\u2019s chrome up', () => {
	const TALL = 800;

	function walled() {
		draw();
		const frame = host.querySelector('.wall') as HTMLElement;
		vi.spyOn(frame, 'getBoundingClientRect').mockReturnValue({
			top: 0,
			bottom: TALL,
			left: 0,
			right: 1200,
			width: 1200,
			height: TALL,
			x: 0,
			y: 0,
			toJSON: () => ({})
		} as DOMRect);
	}

	function pointerAt(clientY: number) {
		document.dispatchEvent(new MouseEvent('pointermove', { clientY, bubbles: true }));
		flushSync();
	}

	it('stays down for movement over the middle of the wall', () => {
		walled();
		pointerAt(TALL / 2);
		expect(wallChrome.up, 'the bar came up for a mouse moved over the pictures').toBe(false);
	});

	it('comes up in the band at the foot, where the bar is', () => {
		walled();
		pointerAt(TALL - 20);
		expect(wallChrome.up, 'the bar did not answer the band it sits in').toBe(true);
	});

	it('comes up below the wall as well as inside it', () => {
		walled();
		pointerAt(TALL + 40);
		expect(wallChrome.up).toBe(true);
	});

	it('still answers the top, which is where the rest of the chrome is', () => {
		walled();
		pointerAt(20);
		expect(wallChrome.up).toBe(true);
	});
});

describe('the keyboard and the wall\u2019s chrome', () => {
	beforeEach(() => vi.useFakeTimers());
	afterEach(() => vi.useRealTimers());

	function press(key: string) {
		document.dispatchEvent(new KeyboardEvent('keydown', { key, bubbles: true }));
		flushSync();
	}

	function bar() {
		return host.querySelector('.stage-bar') as HTMLElement;
	}

	it('raises the bars on Tab, reachable immediately', () => {
		draw();
		expect(bar().inert).toBe(true);
		press('Tab');
		expect(wallChrome.up, 'Tab left the bars away').toBe(true);
		expect(bar().inert, 'the bar came up out of reach of the Tab').toBeFalsy();
	});

	it('holds them while the keyboard is in the bar, and lets them go once it is back on the wall', async () => {
		draw();
		press('Tab');
		bar().querySelector<HTMLButtonElement>('button:not(:disabled)')!.focus();
		await Promise.resolve();
		flushSync();
		vi.advanceTimersByTime(5000);
		flushSync();
		expect(wallChrome.up, 'the bars went from under the keyboard').toBe(true);
		(host.querySelector('.cell') as HTMLElement).dispatchEvent(
			new FocusEvent('focusin', { bubbles: true })
		);
		await Promise.resolve();
		vi.advanceTimersByTime(1600);
		flushSync();
		expect(wallChrome.up, 'the bars stayed after the keyboard left them').toBe(false);
	});

	it('leaves F to the screen change, which raises them once it lands', () => {
		draw();
		press('f');
		expect(wallChrome.up).toBe(false);
	});

	it('brings them back on B when they are away, and sends them away on B when they are up', () => {
		draw();
		press('b');
		expect(wallChrome.up, 'B did not bring the bars back').toBe(true);
		press('b');
		expect(wallChrome.up, 'B did not send the bars away').toBe(false);
	});
});

describe('the band the bar sits in', () => {
	function gridOf() {
		return host.querySelector('.grid') as HTMLElement;
	}

	function reachTheTop() {
		document.dispatchEvent(new MouseEvent('pointermove', { clientY: 0 }));
		flushSync();
	}

	it('is the bar, its float and the top gap again', () => {
		document.documentElement.style.setProperty(FEED_GAP_TOKEN, '8px');
		draw();
		document.documentElement.style.removeProperty(FEED_GAP_TOKEN);
		const frame = host.querySelector('.wall') as HTMLElement;
		expect(frame.style.getPropertyValue('--band')).toBe(`${16 + 8}px`);
	});

	it('is held by the grid while the bar is up, and given back while it is away', () => {
		draw();
		expect(gridOf().classList.contains('held'), 'the band stayed with the bar away').toBe(false);
		reachTheTop();
		expect(gridOf().classList.contains('held'), 'the pictures ran under the bar').toBe(true);
	});

	function laidOutWith(): string[] {
		const seen: string[] = [];
		vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (
			this: HTMLElement
		) {
			if (this.classList.contains('grid')) seen.push(this.className);
			return this.classList.contains('stage-bar') ? 85 : 0;
		});
		return seen;
	}

	it('is there from the first sight of a wall waiting for its start, with nothing sliding', async () => {
		const seen = laidOutWith();
		const wall = draw();
		wall.opening = true;
		flushSync();
		expect(gridOf().classList.contains('unplaced')).toBe(true);
		seen.length = 0;

		await wall.open();
		flushSync();

		expect(wall.waiting).toBe(true);
		const landing = seen.find((one) => one.includes('held') && !one.includes('settling'));
		expect(landing, 'the cells were seen before their room was given').toContain('unplaced');
		expect(gridOf().classList.contains('unplaced'), 'the band never eases again').toBe(false);
	});

	it('eases once the wall is in sight, when a hand reaches for the bar', () => {
		laidOutWith();
		draw();
		reachTheTop();
		expect(gridOf().classList.contains('held')).toBe(true);
		expect(gridOf().classList.contains('unplaced')).toBe(false);
	});

	it('arrives and leaves on the bars\u2019 own token and curves, so a cell never dips', () => {
		const source = readFileSync(
			join(dirname(fileURLToPath(import.meta.url)), 'TheaterWall.svelte'),
			'utf8'
		).replace(/\t/g, '');
		expect(source).toContain(
			'.grid.held {\nmargin-block-end: var(--band);\ntransition: margin-block-end var(--dur-slow) var(--ease);\n}'
		);
		expect(source, 'the band was given back on a curve the top bar does not leave on').toContain(
			'gap: var(--space-2);\ntransition: margin-block-end var(--dur-slow) var(--ease-in);\n}'
		);
		expect(source, 'the room eased under the cells while the wall moved them').toContain(
			'.wall.following .grid {\ntransition: none;\n}'
		);
		expect(source.indexOf('.grid.unplaced {\ntransition: none;\n}')).toBeGreaterThan(
			source.indexOf('.grid.held {')
		);
	});
});

describe('the cells the wall mounts', () => {
	it('mounts one cell per place of the layout, all inside the grid', () => {
		const wall = draw();
		for (const one of LAYOUTS) {
			wall.setLayout(one.id);
			flushSync();
			const mounted = host.querySelectorAll('section.cell');
			expect(mounted, one.id).toHaveLength(one.shape.slots.length);
			expect(host.querySelectorAll('.grid section.cell')).toHaveLength(mounted.length);
			expect(mounted.length).toBeLessThanOrEqual(MOST_CELLS);
		}
	});
});

describe('closing one feed', () => {
	function file(id: string) {
		return {
			id,
			media_type: 'video',
			duration_ms: 1000,
			thumb: false,
			art: null,
			original_filename: null,
			favorite: false,
			rating: null,
			concealed: false,
			width: 1920,
			height: 1080
		};
	}

	const plan: PlaybackPlan = {
		route: 'direct',
		streamable: true,
		url: '/stream',
		reason: '',
		scale_height: null,
		resume_ms: null,
		copy_kind: null,
		duration_ms: 1000,
		projected_realtime: null,
		qualities: [],
		view_at_ms: 0,
		unreadable: null,
		scan_queued: false
	};

	it('leaves the other feed on the very element it was already playing in', () => {
		const wall = draw();
		wall.setLayout('side_by_side');
		for (const [at, cell] of wall.cells.entries()) {
			cell.playing = file(`file-${at}`);
			cell.plan = plan;
			cell.state = 'ready';
		}
		flushSync();
		const before = [...host.querySelectorAll('video')];
		expect(before, 'the wall drew no pictures to move').toHaveLength(2);

		wall.remove(0);
		flushSync();

		const after = [...host.querySelectorAll('video')];
		expect(after).toHaveLength(1);
		expect(after[0], 'the surviving feed was built again from nothing').toBe(before[1]);
	});
});

describe('where the wall puts what it cannot use', () => {
	const source = readFileSync(
		join(dirname(fileURLToPath(import.meta.url)), 'TheaterWall.svelte'),
		'utf8'
	);

	it('centres the leftover, in every case', () => {
		const declared = [...source.matchAll(/^\s*align-content:\s*([a-z]+);\s*$/gm)].map(
			(one) => one[1]
		);

		expect(declared.length).toBeGreaterThan(0);
		expect(new Set(declared)).toEqual(new Set(['center']));
	});
});

it('counts the Audio player beside the bar as one of the bars', () => {
	const source = readFileSync(
		join(dirname(fileURLToPath(import.meta.url)), 'TheaterWall.svelte'),
		'utf8'
	);
	expect(source).toMatch(/const BARS = '[^']*\[data-beside-bar\][^']*';/);
});
