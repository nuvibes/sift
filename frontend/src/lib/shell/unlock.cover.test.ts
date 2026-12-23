// SPDX-License-Identifier: AGPL-3.0-or-later
/* The unlock bar beside what this browser kept of a Not now. */
import { afterEach, beforeEach, expect, it } from 'vitest';
import { session } from './session.svelte';
import { unlock } from './unlock.svelte';

const KEPT = 'sift.unlock.not-now';

beforeEach(() => {
	session.viewer = {
		...{ id: 'u1', role: 'admin', boot: 'b1', secrets_locked: true }
	} as typeof session.viewer;
});

afterEach(() => {
	session.viewer!.secrets_locked = false;
	unlock.follow(null);
	session.viewer = undefined;
	localStorage.clear();
});

it('stays away for the tasks it was put aside with', () => {
	localStorage.setItem(KEPT, JSON.stringify({ user: 'u1', boot: 'b1', at: 3 }));
	expect(unlock.shown(3)).toBe(false);
	expect(unlock.shown(4)).toBe(true);
});

it('is shown where what was kept is not a Not now', () => {
	for (const kept of ['null', '3', '{"user":"u1","boot":"b1","at":"3"}', '{"user":"u1"']) {
		localStorage.setItem(KEPT, kept);
		expect(unlock.shown(1), kept).toBe(true);
	}
});
