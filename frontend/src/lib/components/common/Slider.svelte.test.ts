import { afterEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import Slider from './Slider.svelte';

let host: HTMLElement;

afterEach(() => {
	host?.remove();
});

function render(props: {
	value: number;
	min?: number;
	max?: number;
	step?: number;
	label?: string;
	valueText?: string;
	disabled?: boolean;
	vertical?: boolean;
	class?: string;
}) {
	host = document.createElement('div');
	document.body.append(host);

	const oninput = vi.fn();
	const onchange = vi.fn();
	const all = reactiveProps({ label: 'A slider', ...props, oninput, onchange });
	mount(Slider, { target: host, props: all });
	flushSync();

	const input = host.querySelector('input') as HTMLInputElement;

	return {
		input,
		oninput,
		onchange,
		level: () => {
			const held = input.style.getPropertyValue('--at');
			const found = /\*\s*([0-9.]+)\s*\)$/.exec(held.trim());
			return found ? Number(found[1]) : null;
		},
		drag(to: number) {
			input.value = String(to);
			input.dispatchEvent(new Event('input', { bubbles: true }));
			flushSync();
		},
		release(at: number) {
			input.value = String(at);
			input.dispatchEvent(new Event('change', { bubbles: true }));
			flushSync();
		},
		set(next: Partial<Parameters<typeof render>[0]>) {
			Object.assign(all, next);
			flushSync();
		}
	};
}

describe('how far along it is', () => {
	it('is the distance across the SPAN, not the fraction of the maximum', () => {
		const slider = render({ value: 30, min: 20, max: 40 });

		expect(slider.level()).toBe(0.5);
	});

	it('is drawn from the value snapped to the step, where the browser draws the handle', () => {
		const slider = render({ value: 12.36, min: 0, max: 100, step: 0.1 });

		expect(slider.level()).toBeCloseTo(0.124, 6);
	});

	it('is empty at the start of the scale', () => {
		const slider = render({ value: 20, min: 20, max: 40 });

		expect(slider.level()).toBe(0);
	});

	it('is full at the end of it', () => {
		const slider = render({ value: 40, min: 20, max: 40 });

		expect(slider.level()).toBe(1);
	});

	it('reads as empty where there is only one possible value', () => {
		const slider = render({ value: 0, min: 0, max: 0 });

		expect(slider.level()).toBe(0);
	});

	it('follows the value it is given', () => {
		const slider = render({ value: 0, max: 200 });

		slider.set({ value: 50 });

		expect(slider.level()).toBe(0.25);
	});
});

describe('what it reports', () => {
	it('hands over a number rather than the text in the box', () => {
		const slider = render({ value: 10 });

		slider.drag(40);

		expect(slider.oninput).toHaveBeenCalledWith(40);
		expect(slider.oninput.mock.calls[0][0]).toBeTypeOf('number');
	});

	it('tells a drag from letting go', () => {
		const slider = render({ value: 10 });

		slider.drag(40);
		expect(slider.onchange).not.toHaveBeenCalled();

		slider.release(40);
		expect(slider.onchange).toHaveBeenCalledWith(40);
	});

	it('is not required to report a release', () => {
		host = document.createElement('div');
		document.body.append(host);
		mount(Slider, {
			target: host,
			props: reactiveProps({ label: 'A slider', value: 10, oninput: vi.fn() })
		});
		flushSync();
		const input = host.querySelector('input') as HTMLInputElement;

		input.value = '40';
		expect(() => input.dispatchEvent(new Event('change', { bubbles: true }))).not.toThrow();
	});
});

describe('what it is announced as', () => {
	it('carries the name it was given', () => {
		const slider = render({ value: 10, label: 'Volume' });

		expect(slider.input.getAttribute('aria-label')).toBe('Volume');
	});

	it('says what the number means where the number alone does not', () => {
		const slider = render({ value: 3, max: 6, valueText: '3 of 6' });

		expect(slider.input.getAttribute('aria-valuetext')).toBe('3 of 6');
	});

	it('says nothing where there is nothing to add', () => {
		const slider = render({ value: 3 });

		expect(slider.input.hasAttribute('aria-valuetext')).toBe(false);
	});
});

describe('the shapes it takes', () => {
	it('stands on its end when it is asked to', () => {
		const slider = render({ value: 10, vertical: true });

		expect(slider.input.classList.contains('vertical')).toBe(true);
	});

	it('lies flat otherwise', () => {
		const slider = render({ value: 10 });

		expect(slider.input.classList.contains('vertical')).toBe(false);
	});

	it('keeps its own classes when a caller adds one', () => {
		const slider = render({ value: 10, class: 'level' });

		expect(slider.input.classList.contains('slider')).toBe(true);
		expect(slider.input.classList.contains('level')).toBe(true);
	});

	it('can be turned off', () => {
		const slider = render({ value: 10, disabled: true });

		expect(slider.input.disabled).toBe(true);
	});
});
