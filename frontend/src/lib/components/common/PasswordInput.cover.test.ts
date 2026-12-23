import { afterEach, expect, it } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { reactiveProps } from '$lib/design/testing.svelte';
import PasswordInput from './PasswordInput.svelte';

let drawn: Record<string, unknown> | undefined;

afterEach(async () => {
	if (drawn) await unmount(drawn, { outro: false });
	drawn = undefined;
	document.body.innerHTML = '';
});

it('shows what is typed on a press and hides it on the next, keeping the words', () => {
	const props = reactiveProps({ value: 'pebble-7', autocomplete: 'current-password' as const });
	drawn = mount(PasswordInput, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
	const box = document.querySelector('input')!;
	const reveal = document.querySelector('button')!;
	const says = () => reveal.querySelector('[aria-label]')?.getAttribute('aria-label');
	expect(box.type).toBe('password');
	expect(says()).toBe('Show password');

	reveal.click();
	flushSync();
	expect(box.type).toBe('text');
	expect(box.value).toBe('pebble-7');
	expect(reveal.getAttribute('aria-pressed')).toBe('true');
	expect(says()).toBe('Hide password');

	reveal.click();
	flushSync();
	expect(box.type).toBe('password');
	expect(box.value).toBe('pebble-7');
});
