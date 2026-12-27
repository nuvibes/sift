// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * What answering a guest's request from the bell says: the words and the Undo its card on the
 * Swaps page gives, so one press reads the same wherever it is made.
 */

import { ApiError } from '$lib/api/client';
import { toasts } from '$lib/shell/toasts.svelte';
import {
	declinedToast,
	everyRequest,
	putBackToast,
	REQUEST_WORDS,
	undoDecline,
	type SwapRequestRow
} from './requests';

/** The request as it stands, read before the press that changes it; null where it can't be read. */
export async function requestNow(id: string | null): Promise<SwapRequestRow | null> {
	if (!id) return null;
	try {
		return (await everyRequest(0, id)).items.find((one) => one.id === id) ?? null;
	} catch {
		return null;
	}
}

async function putBack(row: SwapRequestRow): Promise<void> {
	try {
		await undoDecline(row.id);
		toasts.show(putBackToast(row));
	} catch (error) {
		const words = error instanceof ApiError ? (error.detail ?? null) : null;
		toasts.show(words ?? REQUEST_WORDS.notDone, { tone: 'error', failure: error });
	}
}

/** Declined: named as the card names it, with the card's Undo. */
export function saidDeclined(row: SwapRequestRow): void {
	toasts.show(declinedToast(row), {
		action: { label: REQUEST_WORDS.undo, run: () => void putBack(row) }
	});
}
