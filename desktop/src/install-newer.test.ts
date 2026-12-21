/* One update at a time, from the page's Install or from another computer, and only the second
 * runs its installer with no window. */

import { beforeEach, describe, expect, it, vi } from 'vitest';

import { resetElectronStub } from '../test/electron-stub';
import type { LaunchHooks, UpdateOutcome } from './update';

const asked = vi.hoisted(() => ({
	hooks: [] as LaunchHooks[],
	release: null as null | (() => void)
}));
vi.mock('./update', async (original) => ({
	...(await original<typeof import('./update')>()),
	applyUpdate: async (
		_feed: string,
		_keys: unknown,
		hooks: LaunchHooks
	): Promise<UpdateOutcome> => {
		asked.hooks.push(hooks);
		await new Promise<void>((done) => {
			asked.release = done;
		});
		return { ok: false, reason: 'none' };
	}
}));

import { installNewer } from './verbs';

beforeEach(() => {
	resetElectronStub();
	asked.hooks.length = 0;
	asked.release = null;
});

async function untilAsked(count: number): Promise<void> {
	await vi.waitFor(() => expect(asked.hooks).toHaveLength(count));
}

describe('installNewer', () => {
	it('refuses a second update while one is under way, and takes the next once it is over', async () => {
		const first = installNewer('https://feed', async () => {});
		await untilAsked(1);

		expect(await installNewer('https://feed', async () => {}, { silent: true })).toEqual({
			ok: false,
			reason: 'busy'
		});
		expect(asked.hooks).toHaveLength(1);

		asked.release?.();
		expect(await first).toEqual({ ok: false, reason: 'none' });

		const third = installNewer('https://feed', async () => {});
		await untilAsked(2);
		asked.release?.();
		expect(await third).toEqual({ ok: false, reason: 'none' });
	});

	it('runs the installer silently only when asked to, and reads the version from this build', async () => {
		const pressed = installNewer('https://feed', async () => {});
		await untilAsked(1);
		asked.release?.();
		await pressed;

		const fromAfar = installNewer('https://feed', async () => {}, { silent: true });
		await untilAsked(2);
		asked.release?.();
		await fromAfar;

		expect(asked.hooks.map((hooks) => hooks.silent)).toEqual([false, true]);
		/* A checkout (the stub is not packaged) is never updated by a release. */
		expect(asked.hooks.map((hooks) => hooks.running)).toEqual([null, null]);
	});
});
