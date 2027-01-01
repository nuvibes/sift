import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import DateField from './DateField.svelte';

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	host?.remove();
});

function draw(props: Record<string, unknown>): void {
	drawn = mount(DateField, { target: host, props }) as Record<string, unknown>;
	flushSync();
}

function segments(): string[] {
	return [...host.querySelectorAll('[data-segment]')]
		.map((one) => one.textContent?.trim() ?? '')
		.filter((text) => /\w/.test(text));
}

it('draws the day it was given, part by part', () => {
	draw({ value: '1990-04-07' });

	const parts = segments();
	expect(parts).toContain('1990');
	expect(parts).toContain('04');
	expect(parts).toContain('07');
});

it('draws an empty field for a value that is not a day', () => {
	draw({ value: 'sometime in 1990' });

	expect(segments().some((text) => text.includes('1990'))).toBe(false);
});

it('draws an empty field when there is no day at all', () => {
	draw({});

	expect(segments().some((text) => /\d/.test(text))).toBe(false);
});

it('names the control for anybody who cannot see the label beside it', () => {
	draw({ value: '', label: 'Birthdate' });

	expect(host.querySelector('[role="group"]')?.getAttribute('aria-label')).toBe('Birthdate');
});

it('ties the day to the help text a Field draws, and nothing else to it', () => {
	draw({ value: '1990-04-07', id: 'birth', describedBy: 'birth-help' });

	const described = [...host.querySelectorAll('[aria-describedby="birth-help"]')];
	expect(described).toHaveLength(1);
	expect(described[0].id).toBe('birth');
});

it('hands back the day as text, in the shape the column holds', () => {
	const onchange = vi.fn();
	draw({ value: '1990-04-07', onchange });

	const year = host.querySelector<HTMLElement>('[data-segment="year"]');
	year?.focus();
	year?.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true }));
	flushSync();

	expect(onchange).toHaveBeenCalledWith('1991-04-07');
});
