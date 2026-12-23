/* A setting's row by the kind of control it gets: what a drag, a typed time or typed words hand
 * back, and what a greyed or unknown setting says. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import { reactiveProps } from '$lib/design/testing.svelte';
import SettingRow from './SettingRow.svelte';
import type { SettingEntry } from './settings';

const KEY = 'playback.example';
const onchange = vi.fn<(value: unknown) => void>();

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

function draw(over: Partial<SettingEntry>, more: { why?: string; disabled?: boolean } = {}) {
	const entry: SettingEntry = { key: KEY, label: 'Example', value: over.default, ...over };
	const props = reactiveProps({ entry, value: entry.value, onchange, ...more });
	drawn = mount(SettingRow, { target: host, props });
	flushSync();
	return props;
}

const control = () => document.getElementById(`${KEY}-control`) as HTMLInputElement;

function slide(type: 'input' | 'change', to: number) {
	control().value = String(to);
	control().dispatchEvent(new Event(type, { bubbles: true }));
	flushSync();
}

beforeEach(() => {
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) unmount(drawn);
	drawn = null;
	vi.resetAllMocks();
	document.body.innerHTML = '';
});

describe('a proportion', () => {
	it('reads as it is dragged, and is saved once it is let go', () => {
		draw({ default: 40, unit: '%', minimum: 0, maximum: 100 });

		slide('input', 55);
		slide('input', 70);
		expect(host.querySelector('.reading')?.textContent).toBe('70%');
		expect(control().getAttribute('aria-valuetext')).toBe('70%');
		expect(onchange).not.toHaveBeenCalled();

		slide('change', 70);
		expect(onchange).toHaveBeenCalledExactlyOnceWith(70);
	});

	it('reads as what is stored again once the stored value moves', () => {
		const props = draw({ default: 40, unit: '%', minimum: 0, maximum: 100 });
		slide('input', 70);

		props.value = 25;
		flushSync();

		expect(host.querySelector('.reading')?.textContent).toBe('25%');
		expect(control().value).toBe('25');
	});

	it('is saved within its limits', () => {
		draw({ default: 40, unit: '%', minimum: 10, maximum: 90 });

		slide('change', 100);
		slide('change', 0);

		expect(onchange.mock.calls).toEqual([[90], [10]]);
	});
});

it('hands back a time as the setting holds it once the field is left', () => {
	draw({ default: '22:30' });
	const hour = control();
	hour.focus();

	hour.dispatchEvent(new KeyboardEvent('keydown', { key: 'ArrowUp', bubbles: true }));
	flushSync();
	expect(onchange).not.toHaveBeenCalled();
	hour.dispatchEvent(new FocusEvent('focusout', { bubbles: true }));
	flushSync();

	expect(onchange).toHaveBeenCalledExactlyOnceWith('23:30');
});

it('hands back the words typed into a text setting', () => {
	draw({ default: 'Clips', value: 'Stills' });
	expect(control().value).toBe('Stills');

	control().value = 'Harbor';
	control().dispatchEvent(new Event('change', { bubbles: true }));

	expect(onchange).toHaveBeenCalledExactlyOnceWith('Harbor');
});

it('says a setting has no control yet rather than guess at one', () => {
	draw({ default: null, value: null });

	expect(host.textContent).toContain('Not shown, because this setting has no control yet');
	expect(host.querySelector('input, [role="switch"], .ui-select')).toBeNull();
});

it('says why it is greyed when the pointer rests on it', async () => {
	draw({ default: false }, { why: 'Turn on Smart Search first.', disabled: true });
	const greyed = control();
	expect(greyed.matches(':disabled, [aria-disabled="true"]')).toBe(true);

	greyed.dispatchEvent(new PointerEvent('pointermove', { bubbles: true }));

	await vi.waitFor(() => {
		flushSync();
		const hint = document.querySelector('[role="tooltip"]');
		expect(hint?.querySelector('.heading')?.textContent).toBe('Example');
		expect(hint?.textContent).toContain('Turn on Smart Search first.');
	});
});
