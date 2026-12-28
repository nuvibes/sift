/*
 * What a finger's stroke is read as, and the file it carries up, down or across the viewer.
 */
import { afterEach, describe, expect, it, vi } from 'vitest';

import {
	goesOn,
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
	/* jsdom's window is 1024 by 768: a third is 341 across and 256 down. */
	function viewer({ live = true, next = true, previous = true, info = true } = {}) {
		const video = put('<video></video><div class="player-bar"><button>Play</button></div>');
		const follow = vi.fn();
		const land = vi.fn();
		stop = swipeBetween(() => ({ live, next, previous, info, follow, land }))(node);
		return { video, follow, land };
	}

	/* From 500, 400, and far apart in time, so that nothing here is a flick unless it says so. */
	function drag(target: Element, by: [number, number][], slow = true, more: PointerEventInit = {}) {
		const to = by.map(([x, y]): [number, number] => [500 + x, 400 + y]);
		const now = vi.spyOn(Event.prototype, 'timeStamp', 'get').mockReturnValue(0);
		point(target, 'pointerdown', [500, 400], more);
		now.mockReturnValue(slow ? SWIPE_TIME + 1 : 100);
		for (const at of to) point(target, 'pointermove', at, more);
		point(target, 'pointerup', to[to.length - 1], more);
		now.mockRestore();
	}

	it('goes with it from the first few pixels, up to the next and down to the one before', () => {
		const { video, follow, land } = viewer();
		drag(video, [
			[0, -5],
			[10, -100],
			[10, -256]
		]);
		expect(follow.mock.calls).toEqual([
			[0, -100],
			[0, -256]
		]);
		expect(land).toHaveBeenCalledExactlyOnceWith('next');

		drag(video, [[0, 256]]);
		expect(land).toHaveBeenLastCalledWith('previous');
	});

	it('goes out to the right with the finger, and only leans to the left before Info opens', () => {
		const { video, follow, land } = viewer();
		drag(video, [[342, 10]]);
		expect(follow).toHaveBeenLastCalledWith(342, 0);
		expect(land).toHaveBeenLastCalledWith('close');
		drag(video, [[-400, 10]]);
		expect(follow).toHaveBeenLastCalledWith(-120, 0);
		expect(land).toHaveBeenLastCalledWith('info');
	});

	it.each([
		['up', [0, -255]],
		['down', [0, 255]],
		['right', [341, 0]],
		['left', [-341, 0]]
	] as [string, [number, number]][])('goes back when let go of short of a third %s', (_way, by) => {
		const { video, land } = viewer();
		drag(video, [by]);
		expect(land).toHaveBeenCalledExactlyOnceWith(null);
	});

	it('goes back once the finger has come back from its furthest', () => {
		const { video, land } = viewer();
		drag(video, [
			[0, -350],
			[0, -350 + TAKEN_BACK + 1]
		]);
		expect(land).toHaveBeenCalledExactlyOnceWith(null);
	});

	it.each([
		['next', [0, -SWIPE_DISTANCE]],
		['previous', [0, SWIPE_DISTANCE]],
		['close', [SWIPE_DISTANCE, 0]],
		['info', [-SWIPE_DISTANCE, 0]]
	] as [string, [number, number]][])('lands on a flick to %s, no move heard', (way, by) => {
		const { video, land } = viewer();
		const now = vi.spyOn(Event.prototype, 'timeStamp', 'get').mockReturnValue(0);
		point(video, 'pointerdown', [500, 400]);
		point(video, 'pointerup', [500 + by[0], 400 + by[1]]);
		now.mockRestore();
		expect(land).toHaveBeenCalledExactlyOnceWith(way);
	});

	it.each([
		['before the first', { previous: false }, [0, 300], [0, 90]],
		['after the last', { next: false }, [0, -300], [0, -90]],
		['known about it', { info: false }, [-400, 0], [-120, 0]]
	] as [string, object, [number, number], [number, number]][])(
		'gives a little and goes back where there is nothing %s',
		(_what, has, by, given) => {
			const { video, follow, land } = viewer(has);
			drag(video, [by], false);
			expect(follow).toHaveBeenLastCalledWith(...given);
			expect(land).toHaveBeenCalledExactlyOnceWith(null);
		}
	);

	it('goes back when a second finger lands or the browser takes the touch', () => {
		const { video, follow, land } = viewer();
		for (const [type, more] of [
			['pointerdown', { isPrimary: false, pointerId: 4 }],
			['pointercancel', {}]
		] as const) {
			land.mockClear();
			point(video, 'pointerdown', [500, 600]);
			point(video, 'pointermove', [500, 400]);
			point(video, type, [500, 300], more);
			expect(land).toHaveBeenCalledExactlyOnceWith(null);
			follow.mockClear();
			point(video, 'pointermove', [500, 100]);
			point(video, 'pointerup', [500, 100]);
			expect(follow).not.toHaveBeenCalled();
			expect(land).toHaveBeenCalledOnce();
		}
	});

	it('leaves a tap, a mouse, the bar and a viewer that is not listening alone', () => {
		const { video, follow, land } = viewer();
		drag(video, [[5, 3]], false);
		drag(video, [[0, -400]], false, { pointerType: 'mouse' });
		drag(node.querySelector('button')!, [[0, -400]], false);
		drag(node.querySelector('.player-bar')!, [[400, 0]], false);
		stop?.();
		node.remove();
		const idle = viewer({ live: false });
		drag(idle.video, [[0, -400]], false);
		for (const heard of [follow, land, idle.follow, idle.land])
			expect(heard).not.toHaveBeenCalled();
	});
});
