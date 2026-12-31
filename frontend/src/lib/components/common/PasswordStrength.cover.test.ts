import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';

import { api } from '$lib/api/client';
import { reactiveProps, words } from '$lib/design/testing.svelte';
import PasswordStrength from './PasswordStrength.svelte';

const PENDING = "A password that isn't on a list of leaked passwords";
const LEAKED = 'This password is on a list of leaked passwords';

let drawn: Record<string, unknown> | undefined;
let props: { password: string };

beforeEach(() => {
	vi.useFakeTimers();
	vi.spyOn(api, 'post');
	props = reactiveProps({ password: '' });
	drawn = mount(PasswordStrength, { target: document.body, props }) as Record<string, unknown>;
	flushSync();
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = undefined;
	document.body.innerHTML = '';
	vi.restoreAllMocks();
	vi.useRealTimers();
});

function type(password: string): void {
	props.password = password;
	flushSync();
}

async function pause(): Promise<void> {
	await vi.advanceTimersByTimeAsync(350);
	flushSync();
}

const leakRule = () => [...document.querySelectorAll('.rules li')].at(-1)!;

describe('the rule about leaked passwords', () => {
	it('asks once after a pause, and says the password has leaked', async () => {
		vi.mocked(api.post).mockResolvedValue({ breached: true });
		type('pebble');
		type('pebble-7');
		expect(api.post).not.toHaveBeenCalled();
		await pause();

		expect(api.post).toHaveBeenCalledExactlyOnceWith('/auth/password/check', {
			body: { password: 'pebble-7' }
		});
		expect(words(leakRule())).toContain(LEAKED);
		expect(leakRule().classList.contains('failed')).toBe(true);
	});

	it('is met only once the server says so, and pending again at the next letter', async () => {
		vi.mocked(api.post).mockResolvedValue({ breached: false });
		type('pebble-7');
		expect(leakRule().classList.contains('met')).toBe(false);
		await pause();
		expect(leakRule().classList.contains('met')).toBe(true);

		type('pebble-78');
		expect(words(leakRule())).toContain(PENDING);
		expect(leakRule().classList.contains('met')).toBe(false);
	});

	it('does not put the answer for an older password on the one typed since', async () => {
		let answer: (value: { breached: boolean }) => void = () => {};
		vi.mocked(api.post).mockReturnValueOnce(new Promise((done) => (answer = done)));
		type('pebble-7');
		await pause();
		type('pebble-78');

		answer({ breached: true });
		await vi.advanceTimersByTimeAsync(0);
		flushSync();

		expect(words(leakRule())).toContain(PENDING);
	});

	it('stays pending when the question fails', async () => {
		vi.mocked(api.post).mockRejectedValue(new Error('no answer'));
		type('pebble-7');
		await pause();

		expect(words(leakRule())).toContain(PENDING);
		expect(leakRule().className).not.toMatch(/met|failed/);
	});
});
