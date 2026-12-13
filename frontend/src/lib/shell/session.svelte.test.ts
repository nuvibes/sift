/* SPDX-License-Identifier: AGPL-3.0-or-later */
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '$lib/api/client';
import { askSetupAhead, needsSetup, session, type Viewer } from './session.svelte';

afterEach(() => {
	session.viewer = undefined;
});

/** Who the server says this is, as `/auth/me` answers. */
function signedIn(role: 'admin' | 'guest', locked: boolean): void {
	session.viewer = { id: 'u1', username: 'ada', role, locked } as typeof session.viewer;
}

it("is an admin's reader's go-ahead only while the session is not locked", () => {
	signedIn('admin', false);
	expect(session.adminUnlocked).toBe(true);
	signedIn('admin', true);
	expect(session.adminUnlocked).toBe(false);
	expect(session.isAdmin).toBe(true);
	signedIn('guest', false);
	expect(session.adminUnlocked).toBe(false);
});

it('keeps the same object when the same person answers again, and takes what moved', () => {
	session.adopt({ id: 'u1', username: 'ada', role: 'admin', locked: false } as Viewer);
	const held = session.viewer;
	session.adopt({ id: 'u1', username: 'ada', role: 'guest', locked: false } as Viewer);
	expect(session.viewer).toBe(held);
	expect(session.isAdmin).toBe(false);
	session.adopt({ id: 'u2', username: 'bea', role: 'admin', locked: false } as Viewer);
	expect(session.viewer).not.toBe(held);
	expect(session.viewer?.id).toBe('u2');
});

it('hands the answer asked ahead to the next screen that asks, and only to that one', async () => {
	const get = vi
		.spyOn(api, 'get')
		.mockResolvedValueOnce({ needs_setup: true })
		.mockResolvedValueOnce({ needs_setup: false });
	askSetupAhead();
	askSetupAhead();
	expect(get).toHaveBeenCalledTimes(1);
	expect(await needsSetup()).toBe(true);
	expect(await needsSetup()).toBe(false);
	expect(get).toHaveBeenCalledTimes(2);
	get.mockRestore();
});
