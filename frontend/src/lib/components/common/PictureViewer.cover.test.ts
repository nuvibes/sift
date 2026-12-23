/* One picture over the whole screen: what magnifies it, what moves it, and what puts it away. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import PictureViewer from './PictureViewer.svelte';
import { reactiveProps } from '$lib/design/testing.svelte';

const SRC = '/media/wrenfield_1.jpg';

let drawn: Record<string, unknown> | null = null;
let props: { open: boolean; src: string; name: string };

beforeEach(() => {
	/* A picture 400 by 300 at fit, so a pan has an edge to stop at. */
	vi.spyOn(HTMLImageElement.prototype, 'getBoundingClientRect').mockImplementation(function (
		this: HTMLImageElement
	) {
		const scale = Number(this.style.scale || 1);
		return new DOMRect(300 - 200 * scale, 200 - 150 * scale, 400 * scale, 300 * scale);
	});
	props = reactiveProps({ open: true, src: SRC, name: 'the harbour' });
	drawn = mount(PictureViewer, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	vi.restoreAllMocks();
	document.body.innerHTML = '';
});

function find<E extends HTMLElement = HTMLElement>(selector: string): E {
	const found = document.querySelector<E>(selector);
	if (!found) throw new Error(`nothing matches ${selector}`);
	return found;
}

const picture = () => find<HTMLImageElement>('.picture');
const field = () => find('.field');

function pointer(type: string, on: HTMLElement, x: number, y: number): void {
	on.dispatchEvent(
		new PointerEvent(type, { bubbles: true, cancelable: true, button: 0, clientX: x, clientY: y })
	);
	flushSync();
}

function click(on: HTMLElement, x = 300, y = 200, detail = 1): void {
	on.dispatchEvent(new MouseEvent('click', { bubbles: true, clientX: x, clientY: y, detail }));
	flushSync();
}

function wheel(deltaY: number): void {
	field().dispatchEvent(
		new WheelEvent('wheel', { bubbles: true, cancelable: true, deltaY, clientX: 300, clientY: 200 })
	);
	flushSync();
}

describe('the picture', () => {
	it('is drawn at fit under its name, which the sheet is called by', () => {
		expect(picture().getAttribute('src')).toBe(SRC);
		expect(picture().alt).toBe('the harbour');
		expect(find('[role="dialog"] .title').textContent).toBe('the harbour');
		expect(picture().style.scale).toBe('');
		expect(field().style.cursor).toBe('zoom-in');
	});

	it('magnifies on a press and fits again on the next', () => {
		click(picture());
		expect(picture().style.scale).toBe('2');
		expect(field().style.cursor).toBe('zoom-out');

		click(picture());
		expect(picture().style.scale).toBe('');
	});

	it('does not take the second click of a double-click as another press', () => {
		click(picture());
		click(picture(), 300, 200, 2);
		expect(picture().style.scale).toBe('2');
	});

	it('grows with the wheel and never shrinks below fit', () => {
		wheel(-500);
		expect(Number(picture().style.scale)).toBeCloseTo(Math.E, 3);
		wheel(5000);
		expect(picture().style.scale).toBe('');
	});

	it('starts at fit again when the picture changes', () => {
		click(picture());
		props.src = '/media/wrenfield_2.jpg';
		flushSync();
		expect(picture().getAttribute('src')).toBe('/media/wrenfield_2.jpg');
		expect(picture().style.scale).toBe('');
	});
});

describe('dragging a magnified picture', () => {
	it('moves it with the pointer, stops at its edge, and is not a press', () => {
		click(picture());
		pointer('pointerdown', picture(), 300, 200);
		expect(field().style.cursor).toBe('grabbing');
		pointer('pointermove', picture(), 340, 220);
		expect(picture().style.translate).toBe('40px 20px');
		pointer('pointermove', picture(), 2000, 2000);
		expect(picture().style.translate).toBe('200px 150px');

		pointer('pointerup', picture(), 2000, 2000);
		click(picture(), 2000, 2000);
		expect(picture().style.scale, 'the end of a drag fitted the picture').toBe('2');
		expect(props.open).toBe(true);
	});

	it('lets go when the gesture is taken away', () => {
		click(picture());
		pointer('pointerdown', picture(), 300, 200);
		pointer('pointercancel', picture(), 300, 200);
		pointer('pointermove', picture(), 340, 220);
		expect(picture().style.translate).toBe('0px 0px');
		expect(field().style.cursor).toBe('zoom-out');
	});

	it('stays open when a drag ends beside the picture', () => {
		click(picture());
		pointer('pointerdown', field(), 20, 20);
		pointer('pointermove', field(), 60, 20);
		pointer('pointerup', field(), 60, 20);
		expect(props.open).toBe(true);
	});
});

describe('leaving', () => {
	it('closes on a press beside the picture, and not on the picture', () => {
		pointer('pointerup', picture(), 300, 200);
		expect(props.open).toBe(true);
		pointer('pointerup', field(), 20, 20);
		expect(props.open).toBe(false);
	});

	it('closes from the corner', () => {
		find('button[aria-label="Close"]').click();
		flushSync();
		expect(props.open).toBe(false);
	});
});
