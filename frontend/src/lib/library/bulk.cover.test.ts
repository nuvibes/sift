// SPDX-License-Identifier: AGPL-3.0-or-later
/* Unlock, offered where Hidden being locked is what stopped a write. */
import { beforeEach, expect, it, vi } from 'vitest';

const mocks = vi.hoisted(() => ({ show: vi.fn(), ask: vi.fn() }));
vi.mock('$lib/shell/toasts.svelte', () => ({ toasts: { show: mocks.show } }));
vi.mock('$lib/shell/vault.svelte', () => ({ vaultPrompt: { ask: mocks.ask } }));

import { ApiError } from '$lib/api/client';
import { announceKept, announceRefusal, type DeleteDone } from './bulk';

beforeEach(() => vi.clearAllMocks());

const pressUnlock = () => {
	const { action } = mocks.show.mock.calls[0][1];
	expect(action.label).toBe('Unlock');
	expect(mocks.ask).not.toHaveBeenCalled();
	action.run();
	expect(mocks.ask).toHaveBeenCalledTimes(1);
};

it('asks for the PIN from what a delete kept', () => {
	const kept: DeleteDone = {
		changed: 0,
		skipped: 2,
		reason: null,
		reason_many: null,
		vault_locked: true,
		moved: 1,
		in_use: 0,
		in_use_by_sift: false,
		other_reason: 'It is in Hidden.',
		other_reason_many: null,
		extra_copies: 0,
		left: [],
		job_id: null
	};
	announceKept(kept);
	pressUnlock();
});

it('asks for the PIN from one refused write, which is a lock and not a failure', () => {
	announceRefusal(new ApiError(423, 'Locked'));
	expect(mocks.show).toHaveBeenCalledWith(
		'This item is in Hidden. Unlock Hidden to include it.',
		expect.objectContaining({ tone: 'info', icon: 'lock' })
	);
	pressUnlock();
});

it('offers nothing to unlock where the write failed for another reason', () => {
	announceRefusal(new ApiError(500, 'Broken'));
	expect(mocks.show.mock.calls).toEqual([
		["Sift couldn't save the change", { tone: 'error', failure: expect.anything() }]
	]);
});
