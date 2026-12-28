/* The letters down the edge of a wall in name order: one press that a finger slides along. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import LetterIndex from './LetterIndex.svelte';

const jumped = vi.fn();
let host: HTMLElement;
let drawn: Record<string, unknown>;

function draw(backwards = false) {
	drawn = mount(LetterIndex, { target: host, props: { backwards, onjump: jumped } });
	flushSync();
}

beforeEach(() => {
	/* 27 rows of 20. */
	vi.spyOn(HTMLElement.prototype, 'getBoundingClientRect').mockReturnValue(
		new DOMRect(330, 100, 30, 540)
	);
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	void unmount(drawn);
	host.remove();
	jumped.mockClear();
	vi.restoreAllMocks();
});

function press(type: string, clientY = 0) {
	host
		.querySelector('.letters')!
		.dispatchEvent(new MouseEvent(type, { bubbles: true, cancelable: true, clientY }));
	flushSync();
}
const bubble = () => host.querySelector('.bubble')?.textContent?.trim() ?? null;

describe('the letters', () => {
	it('name the one under the finger, and go to the one it leaves', () => {
		draw();
		press('pointermove', 150);
		press('pointerup');
		expect(bubble()).toBeNull();
		press('pointerdown', 125);
		expect(bubble()).toBe('A');
		press('pointermove', 100 + 13 * 20 + 5);
		expect(bubble()).toBe('M');
		expect(jumped).not.toHaveBeenCalled();
		press('pointerup');
		expect(jumped).toHaveBeenCalledExactlyOnceWith('M');
		expect(bubble()).toBeNull();
	});

	it('run the way the names do, and stop at either end', () => {
		draw(true);
		press('pointerdown', 0);
		expect(bubble()).toBe('Z');
		press('pointermove', 9000);
		expect(bubble()).toBe('#');
	});

	it('go nowhere when the finger is taken away', () => {
		draw();
		press('pointerdown', 300);
		press('pointercancel');
		press('pointerup');
		expect(jumped).not.toHaveBeenCalled();
	});

	it('take the first letter before the edge has a height', () => {
		draw();
		vi.mocked(HTMLElement.prototype.getBoundingClientRect).mockReturnValue(new DOMRect());
		press('pointerdown', 300);
		expect(bubble()).toBe('#');
	});
});
