/*
 * The file panel on a phone, growing out of the tile that was pressed and stepping with the finger,
 * and what it hands the file it holds.
 */
import { readFileSync } from 'node:fs';

import { afterEach, beforeEach, describe, expect, it, onTestFinished, vi } from 'vitest';
import { flushSync, mount, unmount, type ComponentProps } from 'svelte';

const run = vi.hoisted(() => ({
	next: 'f-next' as string | null,
	place: null as { at: number; of: number } | null,
	showAsset: vi.fn(),
	stepArrival: vi.fn(async () => {})
}));

vi.mock('$lib/components/AssetView.svelte', async () => ({
	default: (await import('./AssetModalProbe.test.svelte')).default
}));
vi.mock('$lib/player/asset-view', () => ({
	canStepBack: () => true,
	canStepForward: () => true,
	dismissingAsset: () => {},
	dropAhead: () => {},
	lookAhead: () => {},
	placeInList: () => run.place,
	playOn: async () => null,
	runGoesOn: () => false,
	showAsset: run.showAsset,
	showStranger: () => {},
	stepAwayFrom: async () => null,
	stepBack: () => 'f-before',
	stepForward: async () => run.next
}));
vi.mock('$lib/player/dwell.svelte', () => ({
	dwell: { pictures: false, load: async () => {} }
}));
vi.mock('$lib/components/player/swipe', async (importActual) => ({
	...(await importActual<typeof import('$lib/components/player/swipe')>()),
	stepArrival: run.stepArrival
}));

import AssetModal from './AssetModal.svelte';
import { handed } from './AssetModalProbe.test.svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { mini } from '$lib/player/mini.svelte';

const SCREEN = new DOMRect(0, 0, 400, 800);
const TILE = new DOMRect(20, 100, 100, 200);

let host: HTMLElement;
let mounted: Record<string, unknown> | null = null;
let tile: HTMLElement;
/** The first frame of each movement the panel made. */
let moves: string[] = [];

beforeEach(() => {
	run.next = 'f-next';
	run.place = null;
	vi.clearAllMocks();
	moves = [];
	phoneWidth.yes = true;
	const animate = Element.prototype.animate;
	vi.spyOn(Element.prototype, 'animate').mockImplementation(function (
		this: Element,
		frames,
		options
	) {
		if (this.matches('.sheet') && Array.isArray(frames) && frames.length > 0)
			moves.push(JSON.stringify(frames));
		return animate.call(this, frames, options);
	});
	vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
		return this.matches('.sheet') ? SCREEN : new DOMRect();
	});
	host = document.body.appendChild(document.createElement('div'));
	tile = document.body.appendChild(document.createElement('div'));
	tile.className = 'tile-frame';
	tile.innerHTML = '<img alt="">';
	tile.getBoundingClientRect = () => TILE;
});

afterEach(() => {
	if (mounted) void unmount(mounted);
	mounted = null;
	document.body.innerHTML = '';
	phoneWidth.yes = false;
	mini.left();
	vi.restoreAllMocks();
});

const pressOn = (on: Element) =>
	on.dispatchEvent(new PointerEvent('pointerdown', { bubbles: true }));

function open(extra: Partial<ComponentProps<typeof AssetModal>> = {}) {
	const onclose = vi.fn();
	mounted = mount(AssetModal, {
		target: host,
		props: { id: 'f-here', onclose, ...extra },
		intro: true
	});
	flushSync();
	return onclose;
}

/** Close it, and give back the movement it left on: the last one it made. */
async function leave() {
	const going = unmount(mounted!, { outro: true });
	mounted = null;
	flushSync();
	await going;
	return moves.at(-1);
}

const callback = (name: string) => handed.props?.[name] as (...args: unknown[]) => void;
const loaded = (id: string, names: object = { filename: `${id}.jpg` }) => {
	callback('onloaded')({ id, original_filename: null, ...names });
	flushSync();
};
const sheet = () => host.querySelector<HTMLElement>('[role="dialog"]')!;

/* A quarter as wide, its middle at 70, 200 where the screen's is at 200, 400. */
const FROM_THE_TILE = 'translate(-130px, -200px) scale(0.25)';
const IN_PLACE = 'translate(0px, 0px) scale(0.88)';

describe('opening on a phone', () => {
	it('grows out of the tile pressed, and shrinks back into it', async () => {
		pressOn(tile.querySelector('img')!);
		open();
		expect(moves.join()).toContain(FROM_THE_TILE);

		expect(await leave()).toContain(FROM_THE_TILE);
	});

	it('grows in place when nothing was pressed, or the last press was elsewhere', () => {
		pressOn(tile);
		pressOn(document.body);
		open();

		expect(moves.join()).toContain(IN_PLACE);
	});

	it('forgets a press once a panel has opened on it', async () => {
		pressOn(tile);
		open();
		await leave();
		moves = [];
		open();

		expect(moves.join()).toContain(IN_PLACE);
	});

	it.each([
		[
			'has scrolled off the screen',
			() => (tile.getBoundingClientRect = () => new DOMRect(20, -900, 100, 200))
		],
		['has left the wall', () => tile.remove()]
	])('shrinks in place when the tile %s', async (_what, moved) => {
		pressOn(tile);
		open();
		moved();

		expect(await leave()).toContain(IN_PLACE);
	});
});

describe('closing at a desk', () => {
	it.each([
		['shrinks away', false, true],
		['only fades when the clip goes down to the corner', true, false]
	])('%s', async (_what, handover, shrinks) => {
		phoneWidth.yes = false;
		open();
		mini.handover = handover;
		flushSync();
		const left = await leave();

		expect(left).toContain('opacity');
		expect(left!.includes('scale(')).toBe(shrinks);
	});
});

describe("a phone's head", () => {
	it('names the file under its name on disk, else the one it came in under', () => {
		open();
		const title = () => host.querySelector('.title')?.textContent?.trim();
		expect(title()).toBe('');

		loaded('f-here');
		expect(title()).toBe('f-here.jpg');
		loaded('f-here', { filename: null, original_filename: 'camera.jpg' });
		expect(title()).toBe('camera.jpg');
		expect(sheet().getAttribute('aria-label')).toBe('camera.jpg');
	});

	it('leaves by its arrow', () => {
		const onclose = open();
		host.querySelector<HTMLButtonElement>('.head button')!.click();

		expect(onclose).toHaveBeenCalledTimes(1);
	});
});

describe('the name on the strip', () => {
	const name = () => host.querySelector<HTMLButtonElement>('.head .title button');

	it('copies itself when pressed, and says so where a finger opens no tooltip', async () => {
		const wrote = vi.fn(async () => {});
		Object.defineProperty(navigator, 'clipboard', {
			configurable: true,
			value: { writeText: wrote }
		});
		onTestFinished(() => void Reflect.deleteProperty(navigator, 'clipboard'));
		open();
		expect(name(), 'nothing to copy before the file is known').toBeNull();
		callback('onloaded')({ id: 'f-here', filename: 'heron at dusk.mp4' });
		flushSync();

		expect(name()?.textContent?.trim()).toBe('heron at dusk.mp4');
		name()!.click();
		await vi.waitFor(() => expect(wrote).toHaveBeenCalledExactlyOnceWith('heron at dusk.mp4'));
		await vi.waitFor(() =>
			expect(document.querySelector('[role="tooltip"]')?.textContent?.trim()).toBe('Copied')
		);
	});
});

describe('the place in the list on the strip', () => {
	const place = () => host.querySelector('.head .place')?.textContent;

	it('says which one of how many, beside the name', () => {
		run.place = { at: 258, of: 2522 };
		open();
		expect(place()).toBe(`258 of ${(2522).toLocaleString()}`);
	});

	it('says nothing where the list never said how long it is', () => {
		open();
		expect(place()).toBeUndefined();
	});
});

describe('a picture tapped to be alone', () => {
	it('puts the strip and the bar out of sight, and out of reach', () => {
		const css = readFileSync('src/lib/components/AssetModal.svelte', 'utf8');
		const rule =
			/((?:\s*\.sheet\.fills:has\(:global\(\.stage\[data-alone\]\)\)[^{]+)) \{([^}]+)\}/.exec(css);
		expect(rule?.[1]).toContain('.head');
		expect(rule?.[1]).toContain('.acts.fills');
		expect(rule?.[2]).toMatch(/visibility: hidden/);
	});
});

describe('taken aside by a finger', () => {
	it('goes whole with the finger, and eases back when let go of', () => {
		open();
		const pulled = handed.props?.onpulled as (x: number) => void;
		pulled(120);
		flushSync();
		expect(sheet().style.translate).toBe('120px 0');
		expect(sheet().classList.contains('pulled')).toBe(true);
		pulled(0);
		flushSync();
		expect(sheet().style.translate).toBe('');
		expect(sheet().classList.contains('pulled')).toBe(false);
	});
});

describe('stepping on a phone', () => {
	it('brings the file stepped to in from its own side, once, when it has loaded', async () => {
		open();
		callback('onnext')();
		await vi.waitFor(() => expect(run.showAsset).toHaveBeenCalledWith('f-next'));
		loaded('another');
		expect(run.stepArrival).not.toHaveBeenCalled();

		loaded('f-next');
		loaded('f-next');
		expect(run.stepArrival).toHaveBeenCalledTimes(1);
		expect(run.stepArrival).toHaveBeenCalledWith(sheet(), 'next');

		callback('onprevious')();
		loaded('f-before');
		expect(run.stepArrival).toHaveBeenLastCalledWith(sheet(), 'previous');
	});

	it('moves nothing for a file the finger has already carried in', async () => {
		open();
		const carried = handed.props?.oncarried as (way: string) => Promise<boolean>;
		expect(await carried('next')).toBe(true);
		expect(run.showAsset).toHaveBeenLastCalledWith('f-next');
		loaded('f-next');
		expect(await carried('previous')).toBe(true);
		expect(run.showAsset).toHaveBeenLastCalledWith('f-before');
		loaded('f-before');

		expect(run.stepArrival).not.toHaveBeenCalled();
	});

	it('says there was no file to carry in where the run turns out to end', async () => {
		run.next = null;
		open();

		expect(await (handed.props?.oncarried as (way: string) => Promise<boolean>)('next')).toBe(
			false
		);
		expect(run.showAsset).not.toHaveBeenCalled();
	});

	it('moves nothing at a desk', async () => {
		phoneWidth.yes = false;
		open();
		callback('onnext')();
		await vi.waitFor(() => expect(run.showAsset).toHaveBeenCalledWith('f-next'));
		loaded('f-next');

		expect(run.stepArrival).not.toHaveBeenCalled();
	});
});

describe('what the panel holds', () => {
	it('is opened at the moment and on the stretch asked for', () => {
		open({ startAt: 2_000, playUntil: 5_000 });

		expect(handed.props).toMatchObject({ id: 'f-here', startAt: 2_000, playUntil: 5_000 });
	});

	it('keeps Tab on itself while nothing in it can be pressed', () => {
		phoneWidth.yes = false;
		open();
		for (const one of sheet().querySelectorAll('button')) one.disabled = true;
		(document.activeElement as HTMLElement | null)?.blur();
		const tab = new KeyboardEvent('keydown', { key: 'Tab', bubbles: true, cancelable: true });
		window.dispatchEvent(tab);

		expect(tab.defaultPrevented).toBe(true);
		expect(document.activeElement).toBe(sheet());
	});
});
