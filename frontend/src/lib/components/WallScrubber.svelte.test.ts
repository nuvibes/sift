/* The thumb on a phone's joined wall: shown as it moves, dragged to name a place, let go to go. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import WallScrubber from './WallScrubber.svelte';

const jumped = vi.fn();
const props = $state({ joined: true, offset: 0, shown: 10, total: 2522, onjump: jumped });

let host: HTMLElement;
let drawn: Record<string, unknown>;

/* A track 548 tall under a 48px thumb: 500 to travel. */
beforeEach(() => {
	vi.useFakeTimers();
	Object.assign(props, { joined: true, offset: 0, shown: 10, total: 2522 });
	vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockImplementation(function (
		this: HTMLElement
	) {
		return this.classList.contains('track')
			? new DOMRect(312, 100, 48, 548)
			: new DOMRect(312, 100, 48, 48);
	});
	host = document.createElement('div');
	document.body.append(host);
	drawn = mount(WallScrubber, { target: host, props });
	flushSync();
});

afterEach(() => {
	void unmount(drawn);
	host.remove();
	jumped.mockClear();
	vi.restoreAllMocks();
	vi.useRealTimers();
});

const thumb = () => host.querySelector<HTMLElement>('.thumb');
const bubble = () => host.querySelector('.bubble')?.textContent ?? null;

function moveTo(offset: number) {
	props.offset = offset;
	flushSync();
}

function press(type: string, clientY = 0) {
	thumb()!.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientY }));
	flushSync();
}

describe('the scrubber', () => {
	it('is drawn while the wall moves and a moment after', () => {
		expect(thumb()).toBeNull();
		moveTo(1256);
		expect(thumb()?.style.insetBlockStart).toContain('0.5');
		vi.advanceTimersByTime(1600);
		flushSync();
		expect(thumb()).toBeNull();
	});

	it('is nothing on a wall that turns pages, or that fits', () => {
		props.joined = false;
		moveTo(40);
		expect(thumb()).toBeNull();
		Object.assign(props, { joined: true, total: 10 });
		moveTo(20);
		expect(thumb()).toBeNull();
	});

	it('names the place under the finger, and goes there when let go', () => {
		moveTo(1);
		press('pointerdown', 110);
		press('pointermove', 110 + 181.5);
		expect(bubble()).toBe('916 of 2,522');
		expect(jumped).not.toHaveBeenCalled();
		vi.advanceTimersByTime(5000);
		flushSync();
		expect(thumb()).not.toBeNull();
		press('pointerup');
		expect(jumped).toHaveBeenCalledExactlyOnceWith(916);
		expect(bubble()).toBeNull();
		/* It stays where it was let go until the wall is there. */
		expect(thumb()!.style.insetBlockStart).toContain('0.363');
		moveTo(915);
		expect(thumb()!.style.insetBlockStart).toContain('0.364');
	});

	it('stops at either end', () => {
		moveTo(1);
		press('pointerdown', 100);
		press('pointermove', 9000);
		expect(bubble()).toBe('2,522 of 2,522');
		press('pointermove', -50);
		expect(bubble()).toBe('1 of 2,522');
	});

	it('goes nowhere when the finger is taken away from it', () => {
		moveTo(1);
		press('pointerup');
		press('pointermove', 400);
		press('pointerdown', 100);
		press('pointermove', 400);
		press('pointercancel');
		expect(jumped).not.toHaveBeenCalled();
		expect(bubble()).toBeNull();
	});

	it('stays put on a track with no room to travel', () => {
		moveTo(1);
		vi.mocked(HTMLElement.prototype.getBoundingClientRect).mockReturnValue(new DOMRect());
		press('pointerdown', 0);
		press('pointermove', 300);
		expect(bubble()).toBe('2 of 2,522');
	});
});
