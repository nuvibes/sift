// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A guest's requests for a swap into their own Sift, and an admin's answers: the calls, and every
 * word the act, its question and the Requests page put on screen. A refusal's words are the
 * server's.
 */

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { filesNamed, place, type ToastPiece } from '$lib/components/common/toast-pieces';
import { counted } from '$lib/entity/entity-counts';
import { sectionHref, SWAPS_SECTION } from './swaps-page';

export type MySwapRequest = components['schemas']['MySwapRequest'];
export type SwapRequestRow = components['schemas']['SwapRequestRow'];
export type RequestedFile = components['schemas']['RequestedFile'];
type RequestedFiles = components['schemas']['RequestedFiles'];

/** A page of requests, and how many there are in all. */
export interface RequestPage<T> {
	items: T[];
	total: number;
}

/** Requests on the Swaps page, the same address for a guest and an admin. */
export const REQUESTS_HREF = sectionHref(SWAPS_SECTION.requests);
/** Where an admin opens a guest: Settings, under Users. */
export const USERS_HREF = '/settings/users';

/** Requests read at a time, and the most the server hands over in one answer. */
export const REQUESTS_A_PAGE = 20;
const MOST_A_PAGE = 200;

export function askForSwap(assetIds: string[]): Promise<MySwapRequest> {
	return api.post<MySwapRequest>('/swap/requests', { body: { asset_ids: assetIds } });
}

/** The first `wanted` requests, at least a page of them, in as few answers as hold them. */
async function readTo<T extends { id: string }>(
	path: Parameters<typeof api.get>[0],
	wanted: number
): Promise<RequestPage<T>> {
	const upTo = Math.max(REQUESTS_A_PAGE, wanted);
	const found = new Map<string, T>();
	let offset = 0;
	for (;;) {
		const limit = Math.min(MOST_A_PAGE, upTo - offset);
		const page = await api.get<RequestPage<T>>(path, { query: { limit, offset } });
		for (const one of page.items) found.set(one.id, one);
		offset += limit;
		if (offset >= Math.min(upTo, page.total)) {
			return { items: [...found.values()], total: page.total };
		}
	}
}

export function myRequests(wanted = 0): Promise<RequestPage<MySwapRequest>> {
	return readTo<MySwapRequest>('/swap/requests/mine', wanted);
}

/** The next files of a request, from where the list has got to. */
export function filesOfRequest(id: string, offset: number): Promise<RequestedFiles> {
	return api.get<RequestedFiles>(`/swap/requests/${encodeURIComponent(id)}/files`, {
		query: { offset }
	});
}

export function withdrawRequest(id: string): Promise<void> {
	return api.post<void>(`/swap/requests/${encodeURIComponent(id)}/withdraw`);
}

export function everyRequest(wanted = 0): Promise<RequestPage<SwapRequestRow>> {
	return readTo<SwapRequestRow>('/swap/requests', wanted);
}

export function approveRequest(id: string, tunnelId: string): Promise<SwapRequestRow> {
	return api.post<SwapRequestRow>(`/swap/requests/${encodeURIComponent(id)}/approve`, {
		body: { tunnel_id: tunnelId }
	});
}

export function declineRequest(id: string): Promise<void> {
	return api.post<void>(`/swap/requests/${encodeURIComponent(id)}/decline`);
}

/** Undo of a decline: the request waits for an answer again. */
export function undoDecline(id: string): Promise<void> {
	return api.post<void>(`/swap/requests/${encodeURIComponent(id)}/decline/undo`);
}

const files = (n: number) => `${counted(n)} files`;

/** What a file is called by its kind, as Sift says one of them. */
const KINDS: Record<string, string> = { video: 'video', image: 'photo', gif: 'GIF' };
const kindOf = (file: Pick<RequestedFile, 'media_type'>) => KINDS[file.media_type] ?? 'file';

export const REQUEST_WORDS = {
	act: 'Ask for a swap',
	askTitle: (n: number) => `Ask for ${n === 1 ? 'this file' : files(n)} in a swap?`,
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
	filesFailed: "Sift couldn't read the rest of this request's files.",
	notDone: "The request couldn't be updated. Try again.",
	again: 'Try again',
	withdraw: 'Withdraw',
	approve: 'Approve',
	decline: 'Decline',
	undo: 'Undo',
	openSwap: 'Open the swap',
	copy: 'Copy',
	copied: 'Token copied',
	notCopied: "The token couldn't be copied. Select the token and copy it yourself.",
	tokenHow: 'Paste this token under Join a swap in your own Sift.',
	codeHow: 'Check that your own Sift shows the same code, then press They match on your own Sift.',
	from: (guest: string) => `Request from ${guest}`,
	yours: 'Your request',
	you: 'You',
	askedFor: 'asked for',
	/* When it was asked, beside a state that says what has happened to it since. */
	asked: (ago: string) => `Asked ${ago}`,
	the: (file: Pick<RequestedFile, 'media_type'>) => `the ${kindOf(file)}`,
	unnamed: (file: Pick<RequestedFile, 'media_type'>) => `a ${kindOf(file)}`,
	and: 'and',
	andMore: (n: number) => `and ${counted(n)} more files`,
	/* None left to name: the line under it says so. */
	aSwap: 'a swap',
	each: 'Show each',
	unshared: (guest: string) => `no longer shared with ${guest}`,
	noneFrom: (guest: string) => `None of the files ${guest} asked for are in your library now.`,
	noneOfYours: 'None of the files you asked for are shared with you now.',
	isNoLongerShared: (guest: string) => `is no longer shared with ${guest}`,
	noLongerShared: (n: number, of: number, guest: string) =>
		of === 1
			? `This file is no longer shared with ${guest}`
			: n === of
				? `None of these files are shared with ${guest} now`
				: `${counted(n)} of these files are no longer shared with ${guest}`,
	tunnel: 'Choose the tunnel the swap goes through when you approve a request.',
	noun: 'requests'
} as const;

/** Each state in words, as the guest who asked reads it. */
const MINE: Record<MySwapRequest['state'], string> = {
	waiting: 'Waiting for an admin',
	expired: 'No answer came within 14 days',
	withdrawn: 'You withdrew this request',
	declined: 'The admin declined this request',
	open: 'Approved. Join the swap from your own Sift',
	moving: 'In progress',
	done: 'Done',
	ended: 'The swap ended before everything was sent'
};

/** Each state in words, as an admin reads it on the Swaps page. */
const EVERY: Record<Exclude<SwapRequestRow['state'], 'declined'>, string> = {
	waiting: 'Waiting for an answer',
	expired: 'No answer came within 14 days',
	withdrawn: 'Withdrawn',
	emptied: 'Nothing left to send, because none of the files are shared with this guest now',
	open: "Approved. Waiting for the guest's Sift to join",
	moving: 'In progress',
	done: 'Done',
	ended: 'The swap ended before everything was sent'
};

export function mineWords(state: MySwapRequest['state']): string {
	return MINE[state];
}

export function everyWords(row: Pick<SwapRequestRow, 'state'> & Partial<SwapRequestRow>): string {
	if (row.state !== 'declined') return EVERY[row.state];
	const who = row.declined_by_you ? 'You' : (row.declined_by ?? 'An admin');
	return `${who} declined this request`;
}

/** A guest's request as a toast names it: the guest and the files, each a way to them. */
function requestNamed(row: SwapRequestRow): (string | ToastPiece)[] {
	const named = row.files.items.map((file) => ({
		id: file.id,
		name: file.name ?? REQUEST_WORDS.unnamed(file)
	}));
	return [
		place(row.guest_name, USERS_HREF),
		"'s request for ",
		...(named.length ? filesNamed(named, row.files.total) : [REQUEST_WORDS.aSwap])
	];
}

/** What a Decline did, and to whom. */
export function declinedToast(row: SwapRequestRow): (string | ToastPiece)[] {
	return ['Declined ', ...requestNamed(row)];
}

/** What its Undo did. */
export function putBackToast(row: SwapRequestRow): (string | ToastPiece)[] {
	return [...requestNamed(row), ' is waiting for an answer again'];
}
