// SPDX-License-Identifier: AGPL-3.0-or-later
import { beforeEach, describe, expect, it, vi } from 'vitest';

import { ApiError } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import { requestNow, saidDeclined } from './bell-answers';
import * as requests from './requests';
import { REQUEST_WORDS, type SwapRequestRow } from './requests';

const ROW = { id: 'r1', guest_name: 'wren' } as SwapRequestRow;

beforeEach(() => {
	vi.restoreAllMocks();
	vi.spyOn(toasts, 'show').mockReturnValue(0 as never);
	vi.spyOn(requests, 'declinedToast').mockReturnValue(['Declined it']);
	vi.spyOn(requests, 'putBackToast').mockReturnValue(['Waiting again']);
});

describe('the request a bell message is about', () => {
	it('is the row as it stands, or nothing where it is not listed or cannot be read', async () => {
		const every = vi.spyOn(requests, 'everyRequest');
		every.mockResolvedValue({ items: [ROW], total: 1 });
		expect(await requestNow('r1')).toBe(ROW);
		expect(every).toHaveBeenLastCalledWith(0, 'r1');
		expect(await requestNow('other')).toBeNull();
		expect(await requestNow(null)).toBeNull();
		every.mockRejectedValue(new Error('dropped'));
		expect(await requestNow('r1')).toBeNull();
	});
});

describe('a request declined from the bell', () => {
	it('says what the card says, and its Undo takes the decline back and says so', async () => {
		const undo = vi.spyOn(requests, 'undoDecline').mockResolvedValue(undefined);
		saidDeclined(ROW);
		const [words, options] = vi.mocked(toasts.show).mock.calls[0];
		expect(words).toEqual(['Declined it']);
		expect(options?.action?.label).toBe(REQUEST_WORDS.undo);

		options?.action?.run();
		await vi.waitFor(() => expect(toasts.show).toHaveBeenLastCalledWith(['Waiting again']));
		expect(undo).toHaveBeenCalledWith('r1');
	});

	it("says a refused Undo in the server's words", async () => {
		vi.spyOn(requests, 'undoDecline').mockRejectedValue(
			new ApiError(409, 'no', 'wren has asked again since')
		);
		saidDeclined(ROW);
		vi.mocked(toasts.show).mock.calls[0][1]?.action?.run();
		await vi.waitFor(() =>
			expect(toasts.show).toHaveBeenLastCalledWith('wren has asked again since', {
				tone: 'error',
				failure: expect.anything()
			})
		);
	});
});
