/* What the lock triggers say and do when the server refuses, when the tab is left, when the
 * settings change under them, and on the panic shortcut. */
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import LockTriggers from './LockTriggers.svelte';
import { settingChanges } from '$lib/library/changes.svelte';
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
	goto: vi.fn(async () => {}),
	post: vi.fn(),
	show: vi.fn(),
	read: vi.fn(),
	vault: {
		unlocked: false,
		pinSet: true,
		lock: vi.fn(),
		load: vi.fn(async () => {}),
		sessionLocked: vi.fn()
	}
}));

vi.mock('$app/navigation', () => ({ goto: mocks.goto }));
vi.mock('$lib/api/client', () => ({ api: { post: mocks.post } }));
vi.mock('$lib/shell/vault.svelte', () => ({ vault: mocks.vault }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/shell/vault-preferences', async (importOriginal) => ({
	...(await importOriginal<typeof import('$lib/shell/vault-preferences')>()),
	readVaultPreferences: mocks.read
}));

const MINUTE = 60_000;
const UNREACHED = "Sift couldn't be reached, so hidden files may still show in other tabs";

function preferences(over: Partial<VaultPreferences> = {}): VaultPreferences {
	return {
		[CONCEALMENT_KEY]: 'fully_gone',
		[LOCK_AFTER_IDLE_KEY]: 0,
		[LOCK_ON_BLUR_KEY]: false,
		[LOCK_ON_LAUNCH_KEY]: false,
		[LOCK_ON_CLOSE_KEY]: false,
		[APP_LOCK_ENABLED_KEY]: false,
		[APP_LOCK_AFTER_IDLE_KEY]: 0,
		...over
	};
}

let host: HTMLElement;
let drawn: Record<string, unknown> | null = null;

beforeEach(() => {
	vi.useFakeTimers();
	mocks.vault.unlocked = true;
	mocks.vault.lock.mockResolvedValue(true);
	mocks.post.mockResolvedValue(undefined);
	mocks.read.mockResolvedValue(preferences());
	host = document.createElement('div');
	document.body.append(host);
});

afterEach(() => {
	if (drawn) void unmount(drawn);
	drawn = null;
	host.remove();
	Reflect.deleteProperty(document, 'visibilityState');
	vi.useRealTimers();
	vi.clearAllMocks();
});

async function render(): Promise<void> {
	drawn = mount(LockTriggers, { target: host }) as Record<string, unknown>;
	flushSync();
	await vi.advanceTimersByTimeAsync(0);
	flushSync();
}

async function tabBecomes(state: DocumentVisibilityState): Promise<void> {
	Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => state });
	document.dispatchEvent(new Event('visibilitychange'));
	await vi.advanceTimersByTimeAsync(0);
}

function key(init: KeyboardEventInit): KeyboardEvent {
	const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init });
	document.body.dispatchEvent(event);
	return event;
}

describe('leaving the tab', () => {
	it('shuts Hidden and says why, where the setting asks', async () => {
		mocks.read.mockResolvedValue(preferences({ [LOCK_ON_BLUR_KEY]: true }));
		await render();

		await tabBecomes('hidden');

		expect(mocks.vault.lock).toHaveBeenCalledTimes(1);
		expect(mocks.show).toHaveBeenCalledWith('Hidden is locked, because you left the tab.', {
			tone: 'info'
		});
	});

	it('does nothing on coming back to the tab, nor while the setting is off', async () => {
		mocks.read.mockResolvedValue(preferences({ [LOCK_ON_BLUR_KEY]: true }));
		await render();
		await tabBecomes('visible');
		expect(mocks.vault.lock).not.toHaveBeenCalled();

		if (drawn) void unmount(drawn);
		mocks.read.mockResolvedValue(preferences());
		await render();
		await tabBecomes('hidden');
		expect(mocks.vault.lock).not.toHaveBeenCalled();
	});

	it('warns that hidden files may still show when the lock never reached the server', async () => {
		mocks.vault.lock.mockResolvedValue(false);
		mocks.read.mockResolvedValue(preferences({ [LOCK_ON_BLUR_KEY]: true }));
		await render();

		await tabBecomes('hidden');

		expect(mocks.show.mock.calls).toEqual([[UNREACHED, { tone: 'error' }]]);
	});
});

describe('the panic shortcut', () => {
	it('asks for the lock even where Hidden already reads as locked, and keeps the key', async () => {
		mocks.vault.unlocked = false;
		await render();

		const event = key({ key: 'L', ctrlKey: true, shiftKey: true });
		await vi.advanceTimersByTimeAsync(0);

		expect(event.defaultPrevented).toBe(true);
		expect(mocks.vault.lock).toHaveBeenCalledTimes(1);
		expect(mocks.show).toHaveBeenCalledWith('Hidden is locked.', { tone: 'info' });
	});

	it('leaves every other key alone', async () => {
		await render();

		const event = key({ key: 'L', ctrlKey: true });
		await vi.advanceTimersByTimeAsync(0);

		expect(event.defaultPrevented).toBe(false);
		expect(mocks.vault.lock).not.toHaveBeenCalled();
	});
});

describe('the timer that locks Sift', () => {
	const locking = { [APP_LOCK_ENABLED_KEY]: true, [APP_LOCK_AFTER_IDLE_KEY]: 5 };

	it('goes to the lock screen once the server took the lock', async () => {
		mocks.read.mockResolvedValue(preferences(locking));
		await render();

		await vi.advanceTimersByTimeAsync(5 * MINUTE);

		expect(mocks.vault.sessionLocked).toHaveBeenCalledTimes(1);
		expect(mocks.goto).toHaveBeenCalledWith('/locked', { replace: true });
	});

	it('stays on the page when the server refuses the lock', async () => {
		mocks.post.mockRejectedValue(new Error('refused'));
		mocks.read.mockResolvedValue(preferences(locking));
		await render();

		await vi.advanceTimersByTimeAsync(5 * MINUTE);

		expect(mocks.post).toHaveBeenCalledWith('/auth/lock');
		expect(mocks.vault.sessionLocked).not.toHaveBeenCalled();
		expect(mocks.goto).not.toHaveBeenCalled();
	});
});

describe('the settings changing while Sift is open', () => {
	it('starts both timers by the new settings, with no reload', async () => {
		await render();
		await vi.advanceTimersByTimeAsync(60 * MINUTE);
		expect(mocks.vault.lock).not.toHaveBeenCalled();
		expect(mocks.post).not.toHaveBeenCalled();

		mocks.read.mockResolvedValue(
			preferences({
				[LOCK_AFTER_IDLE_KEY]: 2,
				[APP_LOCK_ENABLED_KEY]: true,
				[APP_LOCK_AFTER_IDLE_KEY]: 10
			})
		);
		settingChanges.changed();
		flushSync();
		await vi.advanceTimersByTimeAsync(3 * MINUTE);
		expect(mocks.vault.lock).toHaveBeenCalledTimes(1);
		expect(mocks.post).not.toHaveBeenCalled();

		await vi.advanceTimersByTimeAsync(8 * MINUTE);
		expect(mocks.post).toHaveBeenCalledWith('/auth/lock');
	});

	it('stops a timer the new settings turn off', async () => {
		mocks.read.mockResolvedValue(preferences({ [LOCK_AFTER_IDLE_KEY]: 5 }));
		await render();

		mocks.read.mockResolvedValue(preferences());
		settingChanges.changed();
		flushSync();
		await vi.advanceTimersByTimeAsync(30 * MINUTE);

		expect(mocks.vault.lock).not.toHaveBeenCalled();
	});
});
