import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { flushSync, mount, unmount } from 'svelte';
import LockTriggers from './LockTriggers.svelte';
import { watching } from '$lib/player/watching.svelte';
import {
	APP_LOCK_AFTER_IDLE_KEY,
	APP_LOCK_ENABLED_KEY,
	LOCK_AFTER_IDLE_KEY,
	LOCK_ON_BLUR_KEY,
	LOCK_ON_CLOSE_KEY,
	LOCK_ON_LAUNCH_KEY,
	CONCEALMENT_KEY,
	type VaultPreferences
} from '$lib/shell/vault-preferences';

const mocks = vi.hoisted(() => ({
	post: vi.fn(async () => undefined),
	prefs: null as unknown as VaultPreferences,
	vault: {
		unlocked: false,
		pinSet: false,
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

function quiet(): VaultPreferences {
	return {
		[CONCEALMENT_KEY]: 'fully_gone',
		[LOCK_AFTER_IDLE_KEY]: 0,
		[LOCK_ON_BLUR_KEY]: false,
		[LOCK_ON_LAUNCH_KEY]: false,
		[LOCK_ON_CLOSE_KEY]: false,
		[APP_LOCK_ENABLED_KEY]: true,
		[APP_LOCK_AFTER_IDLE_KEY]: 5
	};
}

let host: HTMLElement;
let component: Record<string, unknown> | undefined;

beforeEach(() => {
	vi.useFakeTimers();
	mocks.post.mockClear();
	mocks.prefs = quiet();
	mocks.vault.unlocked = false;
	mocks.vault.pinSet = true;
	mocks.vault.lock.mockClear();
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

describe('the timer that locks Sift', () => {
	it('asks the server to lock once the quiet spell is up', async () => {
		await render();

		await vi.advanceTimersByTimeAsync(5 * 60_000);

		expect(mocks.post).toHaveBeenCalledWith('/auth/lock');
	});

	it('asks again when the server did not take the lock, until it does', async () => {
		mocks.vault.sessionLocked.mockClear();
		mocks.post
			.mockRejectedValueOnce(new Error('offline'))
			.mockRejectedValueOnce(new Error('offline'));
		await render();

		await vi.advanceTimersByTimeAsync(5 * 60_000);
		expect(mocks.post).toHaveBeenCalledTimes(1);
		expect(mocks.vault.sessionLocked).not.toHaveBeenCalled();

		await vi.advanceTimersByTimeAsync(15_000);
		expect(mocks.post).toHaveBeenCalledTimes(2);
		expect(mocks.vault.sessionLocked).not.toHaveBeenCalled();

		await vi.advanceTimersByTimeAsync(15_000);
		expect(mocks.post).toHaveBeenCalledTimes(3);
		expect(mocks.vault.sessionLocked).toHaveBeenCalledOnce();

		await vi.advanceTimersByTimeAsync(10 * 60_000);
		expect(mocks.post).toHaveBeenCalledTimes(3);
	});

	it('does nothing at all for an account with no PIN', async () => {
		mocks.vault.pinSet = false;

		await render();
		await vi.advanceTimersByTimeAsync(5 * 60_000);

		expect(mocks.post).not.toHaveBeenCalled();
	});

	it('does nothing while the setting is off, PIN or no PIN', async () => {
		mocks.prefs[APP_LOCK_ENABLED_KEY] = false;

		await render();
		await vi.advanceTimersByTimeAsync(5 * 60_000);

		expect(mocks.post).not.toHaveBeenCalled();
	});

	it('treats zero minutes as never', async () => {
		mocks.prefs[APP_LOCK_AFTER_IDLE_KEY] = 0;

		await render();
		await vi.advanceTimersByTimeAsync(24 * 60 * 60_000);

		expect(mocks.post).not.toHaveBeenCalled();
	});
});

describe('a quiet spell while something is playing', () => {
	afterEach(() => {
		while (watching.anything) watching.stopped();
	});

	it('does not lock Sift while a video is playing', async () => {
		watching.started();

		await render();
		await vi.advanceTimersByTimeAsync(30 * 60_000);

		expect(mocks.post).not.toHaveBeenCalled();
	});

	it('does not shut Hidden while a video is playing', async () => {
		mocks.prefs = { ...quiet(), [LOCK_AFTER_IDLE_KEY]: 5 };
		mocks.vault.unlocked = true;
		watching.started();

		await render();
		await vi.advanceTimersByTimeAsync(30 * 60_000);

		expect(mocks.vault.lock).not.toHaveBeenCalled();
	});

	it('starts the clock from the moment it stops, not from before it started', async () => {
		watching.started();
		await render();
		await vi.advanceTimersByTimeAsync(30 * 60_000);
		expect(mocks.post).not.toHaveBeenCalled();

		watching.stopped();
		flushSync();
		await vi.advanceTimersByTimeAsync(5 * 60_000);

		expect(mocks.post).toHaveBeenCalledWith('/auth/lock');
	});

	it('goes on counting while two players are handing a clip between them', async () => {
		watching.started();
		watching.started();
		await render();

		watching.stopped();
		flushSync();
		await vi.advanceTimersByTimeAsync(30 * 60_000);

		expect(mocks.post).not.toHaveBeenCalled();
	});
});

describe('the triggers that shut Hidden', () => {
	beforeEach(() => {
		mocks.prefs = { ...quiet(), [APP_LOCK_ENABLED_KEY]: false };
		mocks.vault.unlocked = true;
	});

	it('shuts Hidden once the quiet spell the setting names is up, and not before', async () => {
		mocks.prefs[LOCK_AFTER_IDLE_KEY] = 5;

		await render();
		await vi.advanceTimersByTimeAsync(4 * 60_000);
		expect(mocks.vault.lock).not.toHaveBeenCalled();
		await vi.advanceTimersByTimeAsync(60_000);

		expect(mocks.vault.lock).toHaveBeenCalledTimes(1);
	});

	it('shuts Hidden when the window is left, only while the setting asks', async () => {
		await render();
		window.dispatchEvent(new Event('blur'));
		await vi.advanceTimersByTimeAsync(0);
		expect(mocks.vault.lock, 'left while the setting was off').not.toHaveBeenCalled();
		unmount(component as Record<string, unknown>);
		component = undefined;

		mocks.prefs[LOCK_ON_BLUR_KEY] = true;
		await render();
		window.dispatchEvent(new Event('blur'));
		await vi.advanceTimersByTimeAsync(0);

		expect(mocks.vault.lock).toHaveBeenCalledTimes(1);
	});

	it('shuts Hidden as the tab closes, only while the setting asks', async () => {
		await render();
		window.dispatchEvent(new Event('pagehide'));
		expect(mocks.vault.lock, 'closed while the setting was off').not.toHaveBeenCalled();
		unmount(component as Record<string, unknown>);
		component = undefined;

		mocks.prefs[LOCK_ON_CLOSE_KEY] = true;
		await render();
		window.dispatchEvent(new Event('pagehide'));

		expect(mocks.vault.lock).toHaveBeenCalledWith({ keepalive: true });
	});
});

describe('while something plays with Hidden open', () => {
	beforeEach(() => {
		mocks.prefs = { ...quiet(), [APP_LOCK_ENABLED_KEY]: false, [LOCK_AFTER_IDLE_KEY]: 5 };
		mocks.vault.unlocked = true;
		mocks.vault.load.mockClear();
	});

	afterEach(() => {
		while (watching.anything) watching.stopped();
	});

	function readsSinceMount(): number {
		return mocks.vault.load.mock.calls.length - 1;
	}

	it('reads often enough that the server counts it as use', async () => {
		watching.started();
		await render();
		await vi.advanceTimersByTimeAsync(5 * 60_000);

		expect(readsSinceMount()).toBeGreaterThanOrEqual(5);
		expect(mocks.vault.lock).not.toHaveBeenCalled();
	});

	it('reads inside half the setting when the setting is short', async () => {
		mocks.prefs[LOCK_AFTER_IDLE_KEY] = 1;
		watching.started();
		await render();
		await vi.advanceTimersByTimeAsync(60_000);

		expect(readsSinceMount()).toBeGreaterThanOrEqual(2);
	});

	it('sends nothing when nothing plays', async () => {
		await render();
		await vi.advanceTimersByTimeAsync(3 * 60_000);

		expect(readsSinceMount()).toBe(0);
	});

	it('sends nothing while Hidden is shut', async () => {
		mocks.vault.unlocked = false;
		watching.started();
		await render();
		await vi.advanceTimersByTimeAsync(5 * 60_000);

		expect(readsSinceMount()).toBe(0);
	});

	it('sends nothing while Lock Hidden after is Never', async () => {
		mocks.prefs[LOCK_AFTER_IDLE_KEY] = 0;
		watching.started();
		await render();
		await vi.advanceTimersByTimeAsync(5 * 60_000);

		expect(readsSinceMount()).toBe(0);
	});
});
