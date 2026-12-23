// SPDX-License-Identifier: AGPL-3.0-or-later
/* A Notice whose having been seen could not be read. */
import { afterEach, expect, it, vi } from 'vitest';
import { notices } from './notices.svelte';

const seenFor = vi.hoisted(() => vi.fn());
vi.mock('$lib/shell/interface-state.svelte', () => ({ seenFor, markSeen: vi.fn() }));

afterEach(() => {
	notices.withdraw('notice.updated');
	seenFor.mockReset();
});

it('is not shown, since it may have been closed already, and is once that can be read', async () => {
	const one = {
		...{ id: 'notice.updated', occasion: '0.2.7', badge: 'New', tone: 'new' },
		...{ sentence: 'Something changed.', action: 'Look', onaction: () => {} }
	} as Parameters<typeof notices.offer>[0];
	seenFor.mockRejectedValueOnce(new Error('no answer'));
	await notices.offer(one);
	expect(notices.showing).toBeNull();

	seenFor.mockResolvedValueOnce(null);
	await notices.offer(one);
	expect(notices.showing?.id).toBe('notice.updated');
});
