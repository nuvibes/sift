// SPDX-License-Identifier: AGPL-3.0-or-later
/* The offer of a reload: taken, and forgotten for a page that starts over. */
import { afterEach, expect, it, vi } from 'vitest';

const get = vi.hoisted(() => vi.fn());
vi.mock('$lib/api/client', () => ({ api: { get } }));

import { BuildWatch } from './build.svelte';

afterEach(() => vi.unstubAllGlobals());

it('starts from the build that answers next once it is forgotten', async () => {
	const watch = new BuildWatch();
	get.mockResolvedValueOnce({ build: 'one' }).mockResolvedValue({ build: 'two' });
	await watch.check();
	await watch.check();
	expect(watch.stale).toBe(true);

	watch.forget();
	expect([watch.stale, watch.loaded]).toEqual([false, null]);
	await watch.check();
	expect([watch.stale, watch.loaded]).toEqual([false, 'two']);
});

it('loads the page again when the reload is pressed', () => {
	const reload = vi.fn();
	vi.stubGlobal('location', { reload });
	new BuildWatch().reload();
	expect(reload).toHaveBeenCalledTimes(1);
});
