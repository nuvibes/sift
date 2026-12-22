// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A guest's requests for a swap into their own Sift, and an admin's answers: the calls, and every
 * word the act, its question and the Requests page put on screen. A refusal's words are the
 * server's.
 */

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { counted } from '$lib/entity/entity-counts';

export type MySwapRequest = components['schemas']['MySwapRequest'];
export type SwapRequestRow = components['schemas']['SwapRequestRow'];

/** The Requests page, the same address for a guest and an admin. */
export const REQUESTS_HREF = '/swap/requests';

export function askForSwap(assetIds: string[]): Promise<MySwapRequest> {
	return api.post<MySwapRequest>('/swap/requests', { body: { asset_ids: assetIds } });
}

export function myRequests(): Promise<MySwapRequest[]> {
	return api.get<MySwapRequest[]>('/swap/requests/mine');
}

export function withdrawRequest(id: string): Promise<void> {
	return api.post<void>(`/swap/requests/${encodeURIComponent(id)}/withdraw`);
}

export function everyRequest(): Promise<SwapRequestRow[]> {
	return api.get<SwapRequestRow[]>('/swap/requests');
}

export function approveRequest(id: string, tunnelId: string): Promise<SwapRequestRow> {
	return api.post<SwapRequestRow>(`/swap/requests/${encodeURIComponent(id)}/approve`, {
		body: { tunnel_id: tunnelId }
	});
}

export function declineRequest(id: string): Promise<void> {
	return api.post<void>(`/swap/requests/${encodeURIComponent(id)}/decline`);
}

const files = (n: number) => (n === 1 ? '1 file' : `${counted(n)} files`);

export const REQUEST_WORDS = {
	act: 'Ask for a swap',
	askTitle: (n: number) => `Ask for ${files(n)} in a swap?`,
	askWhat:
		'Ask the admin to send these files to your own Sift. After your request is approved, join the swap with the token shown under Requests.',
	ask: 'Send request',
	sent: 'Request sent',
	notSent: "The request couldn't be sent",
	show: 'Show requests',
	title: 'Requests',
	mineEmpty: 'You have no requests. Select files and press Ask for a swap to send one.',
	everyEmpty: 'No guest has asked for a swap.',
	failed: "Sift couldn't read the requests.",
	notDone: "The request couldn't be updated. Try again.",
	again: 'Try again',
	withdraw: 'Withdraw',
	approve: 'Approve',
	decline: 'Decline',
	openSwap: 'Open the swap',
	copy: 'Copy',
	copied: 'Token copied',
	notCopied: "The token couldn't be copied. Select the token and copy it yourself.",
	tokenHow: 'Paste this token under Join a swap in your own Sift.',
	codeHow: 'Check that your own Sift shows the same code, then press They match on your own Sift.',
	asked: (n: number) => `Asked for ${files(n)}`,
	noLongerShared: (n: number, guest: string) => `${counted(n)} no longer shared with ${guest}`,
	tunnel: 'Choose the tunnel the swap goes through when you approve a request.',
	noun: 'requests'
} as const;

/** Each state in words, as the guest who asked reads it. */
const MINE: Record<MySwapRequest['state'], string> = {
	waiting: 'Waiting for an admin',
	expired: 'No answer came within 14 days',
	withdrawn: 'You withdrew this request',
	declined: 'Declined',
	open: 'Approved. Join the swap from your own Sift',
	moving: 'In progress',
	done: 'Done',
	ended: 'The swap ended before everything was sent'
};

/** Each state in words, as an admin reads it on the Swaps page. */
const EVERY: Record<SwapRequestRow['state'], string> = {
	waiting: 'Waiting for an answer',
	expired: 'No answer came within 14 days',
	withdrawn: 'Withdrawn',
	declined: 'Declined',
	emptied: 'Nothing left to send, because none of the files are shared with this guest now',
	open: "Approved. Waiting for the guest's Sift to join",
	moving: 'In progress',
	done: 'Done',
	ended: 'The swap ended before everything was sent'
};

export function mineWords(state: MySwapRequest['state']): string {
	return MINE[state];
}

export function everyWords(state: SwapRequestRow['state']): string {
	return EVERY[state];
}
