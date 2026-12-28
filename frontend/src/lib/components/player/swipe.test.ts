/*
 * What a finger's stroke is read as, and the file it carries across the viewer or down it.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
	goesOn,
	PULL_DISTANCE,
	readStroke,
	strokes,
	swipeBetween,
	SWIPE_DISTANCE,
	SWIPE_TIME,
	TAKEN_BACK
} from './swipe';

describe('whether a file let go of goes on', () => {
	const gone = (along: number, more: Partial<Parameters<typeof goesOn>[0]> = {}) =>
		goesOn({ along, across: 0, reach: Math.abs(along), ms: 5_000, ...more }, 130);

	it('does past enough of the way, however slowly it was carried', () => {
		expect(gone(-130)).toBe(true);
		expect(gone(130)).toBe(true);
		expect(gone(-129)).toBe(false);
	});

	it('does on a flick, which needs neither the distance nor the time', () => {
		expect(gone(-SWIPE_DISTANCE, { ms: 200 })).toBe(true);
		expect(gone(SWIPE_DISTANCE, { ms: 200 })).toBe(true);
		expect(gone(-(SWIPE_DISTANCE - 1), { ms: 200 })).toBe(false);
		expect(gone(-100, { ms: 200, across: 90 })).toBe(false);
		expect(gone(-10, { ms: 200, across: 160 })).toBe(false);
	});

	it('does not once the finger has come back from its furthest', () => {
		expect(gone(-200, { reach: 200 + TAKEN_BACK })).toBe(true);
		expect(gone(-200, { reach: 201 + TAKEN_BACK })).toBe(false);
	});
});

describe('which way a stroke went, the one reading a sheet is put away by too', () => {
	it('reads a quick stroke down as down and up as up', () => {
		expect(readStroke(8, 140, 200)).toBe('down');
		expect(readStroke(-8, -140, 200)).toBe('up');
		expect(readStroke(-140, 8, 200)).toBe('left');
		expect(readStroke(140, 8, 200)).toBe('right');
	});

	it('holds a stroke down to the same distance, slant and time as a sideways one', () => {
		expect(readStroke(0, SWIPE_DISTANCE - 1, 100)).toBeNull();
		expect(readStroke(0, 200, SWIPE_TIME + 1)).toBeNull();
		expect(readStroke(90, 100, 100)).toBeNull();
		expect(readStroke(0, SWIPE_DISTANCE, 100)).toBe('down');
	});
});

type Way = 'left' | 'right' | 'up' | 'down';

let node: HTMLElement;
let stop: (() => void) | void;

afterEach(() => {
	stop?.();
	node?.remove();
});

function put(html: string): HTMLElement {
	node = document.createElement('div');
	node.innerHTML = html;
	document.body.append(node);
	return node.firstElementChild as HTMLElement;
}

function point(
	target: Element,
	type: string,
	[x, y]: [number, number],
	more: PointerEventInit = {}
): void {
	target.dispatchEvent(
		new PointerEvent(type, {
			bubbles: true,
			pointerType: 'touch',
			isPrimary: true,
			pointerId: 3,
			clientX: x,
			clientY: y,
			...more
		})
	);
}

describe('the stroke that puts a sheet away, read as it ends', () => {
	function sheet(live = true) {
		const head = put('<h2>Info</h2>');
		const went = vi.fn();
		const on = (way: Way) => () => went(way);
		stop = strokes(() => ({ live, on: { down: on('down') } }))(node);
		return { head, went };
	}

	it('is a quick one down, and one the browser took is nothing', () => {
		const { head, went } = sheet();
		point(head, 'pointerdown', [100, 100]);
		point(head, 'pointercancel', [100, 110]);
		point(head, 'pointerup', [100, 300]);
		expect(went).not.toHaveBeenCalled();

		point(head, 'pointerdown', [100, 100]);
		point(head, 'pointerup', [100, 300]);
		expect(went).toHaveBeenCalledExactlyOnceWith('down');
	});

	it('is not one up, a short one, a mouse, or one on a shut sheet', () => {
		const { head, went } = sheet();
		point(head, 'pointerdown', [100, 300]);
		point(head, 'pointerup', [100, 100]);
		point(head, 'pointerdown', [100, 100]);
		point(head, 'pointerup', [100, 110]);
		point(head, 'pointerdown', [100, 100], { pointerType: 'mouse' });
		point(head, 'pointerup', [100, 300], { pointerType: 'mouse' });
		stop?.();
		node.remove();
		const shut = sheet(false);
		point(shut.head, 'pointerdown', [100, 100]);
		point(shut.head, 'pointerup', [100, 300]);
		expect(went).not.toHaveBeenCalled();
		expect(shut.went).not.toHaveBeenCalled();
	});
});

describe('the file under the finger', () => {
	/* A quarter of jsdom's 1024px window is short of a third of it; half is past it. */
	const SHORT = 256;
	const PAST = 512;

	function viewer({ live = true, next = true, previous = true } = {}) {
		const video = put('<video></video><div class="player-bar"><button>Play</button></div>');
		const follow = vi.fn();
		const land = vi.fn();
		stop = swipeBetween(() => ({ live, next, previous, follow, land }))(node);
		return { video, follow, land };
	}

	/* Far apart in time, so that nothing here is a flick unless it says so. */
	function drag(target: Element, to: [number, number][], slow = true, more: PointerEventInit = {}) {
		const now = vi.spyOn(Event.prototype, 'timeStamp', 'get').mockReturnValue(0);
		point(target, 'pointerdown', [600, 200], more);
		now.mockReturnValue(slow ? SWIPE_TIME + 1 : 100);
		for (const at of to) point(target, 'pointermove', at, more);
		point(target, 'pointerup', to[to.length - 1], more);
		now.mockRestore();
	}

	it('goes with it from the first few pixels, and lands on a slow drag past a third', () => {
		const { video, follow, land } = viewer();
		drag(video, [
			[595, 200],
			[500, 210],
			[600 - PAST, 210]
		]);
		expect(follow.mock.calls).toEqual([
			[-100, 0],
			[-PAST, 0]
		]);
		expect(land).toHaveBeenCalledExactlyOnceWith('next');

		drag(video, [[600 + PAST, 200]]);
		expect(land).toHaveBeenLastCalledWith('previous');
	});

	it('goes back when let go of short of that, or once the finger has come back', () => {
		const { video, land } = viewer();
		drag(video, [[600 - SHORT, 200]]);
		drag(video, [
			[600 - PAST, 200],
			[600 - PAST + TAKEN_BACK + 1, 200]
		]);
		expect(land.mock.calls).toEqual([[null], [null]]);
	});

	it('lands on a flick with no move heard on the way', () => {
		const { video, land } = viewer();
		drag(video, [[600 - SWIPE_DISTANCE, 200]], false);
		expect(land).toHaveBeenCalledExactlyOnceWith('next');
	});

	it('gives a little and goes back where there is nothing that way', () => {
		const { video, follow, land } = viewer({ next: false });
		drag(video, [[500, 200]], false);
		expect(follow).toHaveBeenCalledWith(-30, 0);
		expect(land).toHaveBeenCalledExactlyOnceWith(null);
	});

	it('follows a pull down and puts the viewer away past the distance', () => {
		const { video, follow, land } = viewer();
		drag(video, [[610, 200 + PULL_DISTANCE]]);
		expect(follow).toHaveBeenCalledWith(0, PULL_DISTANCE);
		expect(land).toHaveBeenLastCalledWith('down');

		drag(video, [[610, 199 + PULL_DISTANCE]]);
		expect(land).toHaveBeenLastCalledWith(null);
	});

	it('never carries the file above where it rests', () => {
		const { video, follow, land } = viewer();
		drag(video, [
			[600, 220],
			[600, 100]
		]);
		expect(follow).toHaveBeenLastCalledWith(0, 0);
		expect(land).toHaveBeenCalledExactlyOnceWith(null);
	});

	it('leaves a stroke up alone, and a pull in a box scrolled off its top', () => {
		const { video, follow, land } = viewer();
		drag(video, [[600, 20]], false);
		Object.defineProperty(node, 'scrollTop', { configurable: true, get: () => 40 });
		drag(video, [[600, 400]], false);
		expect(follow).not.toHaveBeenCalled();
		expect(land).not.toHaveBeenCalled();
	});

	it('goes back when a second finger lands or the browser takes the touch', () => {
		const { video, follow, land } = viewer();
		for (const [type, more] of [
			['pointerdown', { isPrimary: false, pointerId: 4 }],
			['pointercancel', {}]
		] as const) {
			land.mockClear();
			point(video, 'pointerdown', [600, 200]);
			point(video, 'pointermove', [400, 200]);
			point(video, type, [300, 200], more);
			expect(land).toHaveBeenCalledExactlyOnceWith(null);
			follow.mockClear();
			point(video, 'pointermove', [100, 200]);
			point(video, 'pointerup', [100, 200]);
			expect(follow).not.toHaveBeenCalled();
			expect(land).toHaveBeenCalledOnce();
		}
	});

	it('leaves a tap, a mouse, a control and a viewer that is not listening alone', () => {
		const { video, follow, land } = viewer();
		drag(video, [[605, 203]], false);
		drag(video, [[100, 200]], false, { pointerType: 'mouse' });
		drag(node.querySelector('button')!, [[100, 200]], false);
		stop?.();
		node.remove();
		const idle = viewer({ live: false });
		drag(idle.video, [[100, 200]], false);
		for (const heard of [follow, land, idle.follow, idle.land])
			expect(heard).not.toHaveBeenCalled();
	});
});
