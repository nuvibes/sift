/* The click a stroke may leave is swallowed for a moment, and a later one is a click again. */
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { swipeBetween } from './swipe';

let stop: (() => void) | void;
let node: HTMLElement;
const land = vi.fn();
const clicked = vi.fn();

beforeEach(() => {
	vi.useFakeTimers();
	node = document.body.appendChild(document.createElement('div'));
	node.append(document.createElement('img'));
	node.addEventListener('click', clicked);
	stop = swipeBetween(() => ({
		live: true,
		next: true,
		previous: true,
		info: true,
		follow: () => {},
		land
	}))(node);
});
afterEach(() => {
	stop?.();
	document.body.innerHTML = '';
	vi.useRealTimers();
	vi.resetAllMocks();
});

function stroke() {
	for (const [type, clientX] of [
		['pointerdown', 300],
		['pointerup', 100]
	] as const)
		node.firstElementChild!.dispatchEvent(
			new PointerEvent(type, {
				bubbles: true,
				pointerType: 'touch',
				isPrimary: true,
				pointerId: 3,
				clientX,
				clientY: 200
			})
		);
}
const click = () => (node.firstElementChild as HTMLElement).click();

it('takes the click that comes with the stroke, and only that one', () => {
	stroke();
	expect(land).toHaveBeenCalledExactlyOnceWith('info');

	click();
	expect(clicked).not.toHaveBeenCalled();
	click();
	expect(clicked).toHaveBeenCalledOnce();
});

it('lets a click through once the moment has passed with none', () => {
	stroke();

	vi.advanceTimersByTime(400);
	click();

	expect(clicked).toHaveBeenCalledOnce();
});
