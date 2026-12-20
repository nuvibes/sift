/* A key, a press or a scroll puts the quiet spell back to its start; nothing else does. */

import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import LockTriggers from './LockTriggers.svelte';
import {
	APP_LOCK_AFTER_IDLE_KEY,
	APP_LOCK_ENABLED_KEY,
	CONCEALMENT_KEY,
	LOCK_AFTER_IDLE_KEY,
	LOCK_ON_BLUR_KEY,
	LOCK_ON_CLOSE_KEY,
	LOCK_ON_LAUNCH_KEY,
	type VaultPreferences
} from '$lib/shell/vault-preferences';

const mocks = vi.hoisted(() => ({
	post: vi.fn(async () => undefined),
	prefs: null as unknown as VaultPreferences,
	vault: {
		unlocked: false,
		pinSet: true,
		lock: vi.fn(async () => true),
		load: vi.fn(async () => {}),
		sessionLocked: vi.fn()
	}
}));

vi.mock('$app/navigation', () => ({ goto: () => Promise.resolve() }));
vi.mock('$lib/api/client', () => ({ api: { post: mocks.post } }));
vi.mock('$lib/shell/vault.svelte', () => ({ vault: mocks.vault }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: () => {} } }));
vi.mock('$lib/shell/vault-preferences', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/shell/vault-preferences')>()),
	readVaultPreferences: async () => mocks.prefs
}));

let host: HTMLElement;
let component: Record<string, unknown> | undefined;

beforeEach(() => {
	vi.useFakeTimers();
	mocks.post.mockClear();
	mocks.prefs = {
		[CONCEALMENT_KEY]: 'fully_gone',
		[LOCK_AFTER_IDLE_KEY]: 0,
		[LOCK_ON_BLUR_KEY]: false,
		[LOCK_ON_LAUNCH_KEY]: false,
		[LOCK_ON_CLOSE_KEY]: false,
		[APP_LOCK_ENABLED_KEY]: true,
		[APP_LOCK_AFTER_IDLE_KEY]: 5
	};
});

afterEach(() => {
	if (component) unmount(component);
	component = undefined;
	host?.remove();
	vi.useRealTimers();
});

async function render(): Promise<void> {
	host = document.createElement('div');
	document.body.append(host);
	component = mount(LockTriggers, { target: host }) as Record<string, unknown>;
	flushSync();
	await vi.advanceTimersByTimeAsync(0);
	flushSync();
}

const INPUTS: [string, () => void][] = [
	['a key', () => window.dispatchEvent(new KeyboardEvent('keydown', { key: 'j' }))],
	['a press', () => window.dispatchEvent(new PointerEvent('pointerdown'))],
	['a scroll', () => document.body.dispatchEvent(new Event('scroll'))]
];

describe('input before the quiet spell is up', () => {
	it.each(INPUTS)('%s starts it again', async (_name, input) => {
		await render();
		await vi.advanceTimersByTimeAsync(4 * 60_000);
		input();
		await vi.advanceTimersByTimeAsync(4 * 60_000);
		expect(mocks.post).not.toHaveBeenCalled();
		await vi.advanceTimersByTimeAsync(60_000);
		expect(mocks.post).toHaveBeenCalledWith('/auth/lock');
	});

	it('a pointer only moving is not input', async () => {
		await render();
		await vi.advanceTimersByTimeAsync(4 * 60_000);
		window.dispatchEvent(new PointerEvent('pointermove'));
		await vi.advanceTimersByTimeAsync(60_000);
		expect(mocks.post).toHaveBeenCalledWith('/auth/lock');
	});
});
