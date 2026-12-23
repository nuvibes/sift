// SPDX-License-Identifier: AGPL-3.0-or-later
/* Picks kept for a session, where the tab's storage refuses to be read. */
import { afterEach, expect, it, vi } from 'vitest';
import { keepExchangePicks, takeExchangePicks } from './exchange';

afterEach(() => {
	vi.restoreAllMocks();
	sessionStorage.clear();
});

it('starts with none, and does not lose them', () => {
	const picks = [{ kind: 'asset', id: 'a1', name: 'beach' }] as const;
	keepExchangePicks('s1', picks);
	const refused = vi.spyOn(Storage.prototype, 'getItem').mockImplementation(() => {
		throw new DOMException('refused', 'SecurityError');
	});
	expect(takeExchangePicks('s1')).toEqual([]);
	refused.mockRestore();
	expect(takeExchangePicks('s1')).toEqual(picks);
});
