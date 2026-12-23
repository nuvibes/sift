/* The hue slider under the square: followed on every step, stored when it is let go of. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

vi.mock('$lib/shell/clipboard', () => ({ copyText: async () => true }));

import { reactiveProps } from '$lib/design/testing.svelte';
import ColorPicker from './ColorPicker.svelte';
import { toHex, toHsv } from './hsv';

const oninput = vi.fn();
const onchange = vi.fn();
let props: { label: string; value: string; oninput: typeof oninput; onchange: typeof onchange };
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	oninput.mockReset();
	onchange.mockReset();
});

afterEach(() => {
	if (drawn) unmount(drawn, { outro: false });
	drawn = null;
	vi.useRealTimers();
	document.body.innerHTML = '';
});

function draw(value: string): void {
	props = reactiveProps({ label: 'Accent', value, oninput, onchange });
	drawn = mount(ColorPicker, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
}

const slider = () => document.querySelector<HTMLInputElement>('input[type="range"]')!;
const box = () => document.querySelector<HTMLInputElement>('.entry input')!;

function slide(to: number, type: 'input' | 'change'): void {
	slider().value = String(to);
	slider().dispatchEvent(new Event(type, { bubbles: true }));
	flushSync();
}

const full = (hue: number) => toHex({ hue, saturation: 1, value: 1 });

describe('the hue', () => {
	it('stands at the one of the colour in force, and is said in degrees', () => {
		draw(full(120));
		expect(slider().value).toBe('120');
		expect(slider().getAttribute('aria-label')).toBe('Accent: hue');
		expect(slider().getAttribute('aria-valuetext')).toBe('120 degrees');
	});

	it('paints every step of a drag, and stores only the one it is let go at', () => {
		draw(full(120));
		slide(180, 'input');
		slide(240, 'input');
		expect(oninput.mock.calls).toEqual([[full(180)], [full(240)]]);
		expect(onchange).not.toHaveBeenCalled();
		expect(box().value).toBe(full(240));

		slide(240, 'change');
		expect(onchange).toHaveBeenCalledExactlyOnceWith(full(240));
		expect(slider().getAttribute('aria-valuetext')).toBe('240 degrees');
	});

	it('changes nothing else: the color stays as strong and as bright as it was', () => {
		draw(toHex({ hue: 120, saturation: 0.5, value: 0.6 }));
		slide(300, 'change');
		const now = toHsv(onchange.mock.calls[0][0] as string)!;
		expect(now.hue).toBeCloseTo(300, 0);
		expect(now.saturation).toBeCloseTo(0.5, 1);
		expect(now.value).toBeCloseTo(0.6, 1);
	});

	it('can be chosen for a grey, which has none, and is kept when the grey comes back', () => {
		const grey = toHex({ hue: 0, saturation: 0, value: 0.5 });
		draw(grey);
		slide(200, 'change');
		expect(onchange).toHaveBeenCalledExactlyOnceWith(grey);
		expect(slider().value).toBe('200');
	});
});
