// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A guest's requests for a swap into their own Sift, and an admin's answers: the calls, and every
 * word the act, its question and the Requests page put on screen. A refusal's words are the
 * server's.
 */

import { api } from '$lib/api/client';
import { readTo } from '$lib/api/read-to';
import type { components } from '$lib/api/schema';
import { filesNamed, place, thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import type { Verb } from '$lib/components/common/verbs';
import { counted, filesSaid } from '$lib/entity/entity-counts';
import { sectionHref, SWAPS_SECTION } from './swaps-page';

export type MySwapRequest = components['schemas']['MySwapRequest'];
export type SwapRequestRow = components['schemas']['SwapRequestRow'];
export type RequestedFile = components['schemas']['RequestedFile'];
export type SentBefore = components['schemas']['SentBefore'];
export type GuestSent = components['schemas']['GuestSent'];
type RequestedFiles = components['schemas']['RequestedFiles'];
type SentFiles = components['schemas']['SentFiles'];
/** One thing a guest asks for besides a file, as the request names it. */
export type AskedThing = components['schemas']['AskedThing'];
export type ThingKind = AskedThing['kind'];

/** A page of requests, and how many there are in all. */
export interface RequestPage<T> {
	items: T[];
	total: number;
}

/** Requests on the Swaps page, the same address for a guest and an admin. */
export const REQUESTS_HREF = sectionHref(SWAPS_SECTION.requests);
/** Where an admin opens a guest: Settings, under Users. */
export const USERS_HREF = '/settings/users';

/** Requests read at a time. */
const REQUESTS_A_PAGE = 20;

export function askForSwap(assetIds: string[], things: AskedThing[] = []): Promise<MySwapRequest> {
	return api.post<MySwapRequest>('/swap/requests', { body: { asset_ids: assetIds, things } });
}

/** The first `wanted` of a list, at least a page of them; with `holding`, on to that one. */
function pageOf<T>(
	path: Parameters<typeof api.get>[0],
	keyOf: (row: T) => string,
	wanted: number,
	holding?: string
): Promise<RequestPage<T>> {
	return readTo(
		(offset, limit) => api.get<RequestPage<T>>(path, { query: { limit, offset } }),
		keyOf,
		Math.max(REQUESTS_A_PAGE, wanted),
		{ holding }
	);
}

export function myRequests(wanted = 0, holding?: string): Promise<RequestPage<MySwapRequest>> {
	return pageOf<MySwapRequest>('/swap/requests/mine', (one) => one.id, wanted, holding);
}

/** The next files of a request, from where the list has got to. */
export function filesOfRequest(id: string, offset: number): Promise<RequestedFiles> {
	return api.get<RequestedFiles>(`/swap/requests/${encodeURIComponent(id)}/files`, {
		query: { offset }
	});
}

/** The next files of a request its guest was sent in an earlier swap. */
export function sentBefore(id: string, offset: number): Promise<SentFiles> {
	return api.get<SentFiles>(`/swap/requests/${encodeURIComponent(id)}/sent`, {
		query: { offset }
	});
}

/** The guests who were sent files in swaps opened for their requests, the newest sending first. */
export function guestsSent(wanted = 0): Promise<RequestPage<GuestSent>> {
	return pageOf<GuestSent>('/swap/sent', (one) => one.guest_id, wanted);
}

/** The next files one guest was sent, newest first. */
export function sentToGuest(guestId: string, offset: number): Promise<SentFiles> {
	return api.get<SentFiles>(`/swap/sent/${encodeURIComponent(guestId)}`, { query: { offset } });
}

export function withdrawRequest(id: string): Promise<void> {
	return api.post<void>(`/swap/requests/${encodeURIComponent(id)}/withdraw`);
}

export function everyRequest(wanted = 0, holding?: string): Promise<RequestPage<SwapRequestRow>> {
	return pageOf<SwapRequestRow>('/swap/requests', (one) => one.id, wanted, holding);
}

/** Approve leaves out the files the guest was already sent, unless `sendAgain`. */
export function approveRequest(
	id: string,
	tunnelId: string,
	sendAgain = false
): Promise<SwapRequestRow> {
	return api.post<SwapRequestRow>(`/swap/requests/${encodeURIComponent(id)}/approve`, {
		body: { tunnel_id: tunnelId, send_again: sendAgain }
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
/** One file by its name, or as the one picked where there is no name to show. */
const oneFile = (name: string | null) => (name ? `the file "${name}"` : 'the file you chose');

/** What a file is called by its kind, as Sift says one of them. */
const KINDS: Record<string, string> = { video: 'video', image: 'photo', gif: 'GIF' };
/** What one thing of each kind is called, and several: History's own words. */
export const THING_WORDS: Record<ThingKind, readonly [string, string]> = {
	person: ['Person', 'People'],
	site: ['Site', 'Sites'],
	tag: ['Tag', 'Tags'],
	folder: ['folder', 'folders'],
	collection: ['Collection', 'Collections'],
	photo_set: ['Photo Set', 'Photo Sets'],
	song: ['Song', 'Songs']
};
type Asked = Pick<RequestedFile, 'media_type'> & { kind?: string };
const isThing = (kind: string | undefined): kind is ThingKind =>
	kind !== undefined && kind in THING_WORDS;
const kindOf = (asked: Asked) =>
	isThing(asked.kind) ? THING_WORDS[asked.kind][0] : (KINDS[asked.media_type ?? ''] ?? 'file');

export const REQUEST_WORDS = {
	act: 'Ask for a Swap',
	askTitle: (n: number, name: string | null = null) =>
		`Ask for ${n > 1 ? files(n) : oneFile(name)} in a Swap?`,
	askWhat: (n: number, name: string | null = null) =>
		`Ask an admin to send ${n > 1 ? `these ${files(n)}` : oneFile(name)} to your own Sift. After they approve your request, join the Swap using the token under Requests.`,
	/** One thing by its kind and name, or several of one kind counted. */
	askThingsTitle: (kind: ThingKind, names: string[]) =>
		names.length === 1
			? `Ask for the ${THING_WORDS[kind][0]} "${names[0]}" in a Swap?`
			: `Ask for ${counted(names.length)} ${THING_WORDS[kind][1]} in a Swap?`,
	askThingsWhat: (kind: ThingKind, names: string[]) => {
		const [one, many] = THING_WORDS[kind];
		const alone = names.length === 1;
		const these = alone ? `the ${one} "${names[0]}"` : `these ${counted(names.length)} ${many}`;
		const as = alone ? `the ${one} is` : `the ${many} are`;
		return `Ask an admin to send every file of ${these} that's shared with you, as ${as} when the request is approved. After that, join the Swap using the token under Requests.`;
	},
	/** Files and things together, or things of several kinds. */
	askPicksTitle: (n: number) => `Ask for ${counted(n)} things in a Swap?`,
	askPicksWhat:
		'Ask an admin to send the files you chose to your own Sift, along with shared files from anything else you chose. After they approve your request, join the Swap using the token under Requests.',
	ask: 'Send request',
	/** Said before what was asked for, by name. */
	sent: 'Request sent for ',
	/** What was left out because it already waits in another request of the asker. */
	leftOut: (said: string, n: number) =>
		`${said} of the things you chose ${n === 1 ? "wasn't" : "weren't"} included, because ${n === 1 ? "it's" : "they're"} already in another request.`,
	notSent: "Sift couldn't send the request",
	show: 'Show requests',
	title: 'Requests',
	mineEmpty:
		'No requests yet. To send one, choose Ask for a Swap in the menu of a file, Person, Tag or other item.',
	everyEmpty: 'No guests have asked for a Swap yet.',
	failed: "Sift couldn't load your requests.",
	filesFailed: "Sift couldn't load the rest of this request's files.",
	noTunnel: 'Select a tunnel for the Swap.',
	notDone: "Sift couldn't update the request. Try again.",
	again: 'Try again',
	withdraw: 'Withdraw',
	approve: 'Approve',
	decline: 'Decline',
	undo: 'Undo',
	openSwap: 'Open the Swap',
	copy: 'Copy',
	copied: 'Token copied',
	notCopied: "Sift couldn't copy the token. Select the token and copy it yourself.",
	tokenHow: 'In your own Sift, choose Join a Swap and paste this token.',
	codeHow: 'Check that your own Sift shows the same code, then click They match there.',
	from: (guest: string) => `Request from ${guest}`,
	yours: 'Your request',
	you: 'You',
	askedFor: 'asked for',
	/* When it was asked, beside a state that says what has happened to it since. */
	asked: (ago: string) => `Asked ${ago}`,
	the: (asked: Asked) => `the ${kindOf(asked)}`,
	unnamed: (asked: Asked) => `a ${kindOf(asked)}`,
	and: 'and',
	/** Files where every one asked for is a file, things where a request names any. */
	andMore: (n: number, things = false) =>
		`and ${counted(n)} more ${things ? (n === 1 ? 'thing' : 'things') : n === 1 ? 'file' : 'files'}`,
	/** Beside a thing: how many files of it its guest may see now. */
	holds: (n: number, guest: string | null) => `${filesSaid(n)} shared with ${guest ?? 'you'} now`,
	sentOne: (guest: string) => `${guest} was already sent`,
	sentOneFile: 'the file',
	sentOn: (when: string) => `on ${when}`,
	sentSome: (n: number, guest: string) =>
		`${guest} was already sent ${counted(n)} of the files asked for`,
	sentWhich: 'Show which',
	/* The tick beside Approve, and what Approve does without it. */
	sendAgain: 'Send again',
	leavesOut: (n: number, guest: string) =>
		n === 1
			? `${guest} already received this file. To send it again, select Send again before you approve.`
			: `${guest} already received these ${counted(n)} files. To send them again, select Send again before you approve.`,
	sentFailed: "Sift couldn't check which files you already sent.",
	deleted: (n: number, guest: string) =>
		n === 1
			? `One item ${guest} asked for was deleted since`
			: `${counted(n)} items ${guest} asked for were deleted since`,
	/* None left to name: the line under it says so. */
	aSwap: 'a Swap',
	each: 'Show each',
	unshared: (guest: string) => `no longer shared with ${guest}`,
	noneFrom: (guest: string) => `None of the items ${guest} asked for are in your library anymore.`,
	noneOfYours: 'None of the items you asked for are shared with you anymore.',
	isNoLongerShared: (guest: string) => `is no longer shared with ${guest}`,
	noLongerShared: (n: number, of: number, guest: string, things = false) =>
		n === of
			? `None of the items ${guest} asked for are shared with ${guest} anymore`
			: `${counted(n)} of these ${things ? 'items' : 'files'} aren't shared with ${guest} anymore`,
	tunnel: 'Select the tunnel to use when you approve a request.',
	sentTitle: 'Sent to guests',
	sentWhy:
		"Files you sent to each guest by approving their requests. This doesn't include Swaps you started yourself.",
	/** Said after the guest's name, which is a link. */
	sentTo: (files: number, requests: number) =>
		`was sent ${filesSaid(files)} and has ${counted(requests)} ${requests === 1 ? 'request' : 'requests'}`,
	sentLast: (when: string) => `Last sent ${when}`,
	sentEach: 'Show each',
	guestsFailed: "Sift couldn't read what was sent to guests.",
	noun: 'requests'
} as const;

/** The one row every menu that offers the act draws: a file's and every kind of thing's. */
export function askVerb(run: (ids: string[]) => void): Verb {
	return { id: 'ask', label: REQUEST_WORDS.act, icon: 'swap_horiz', group: 'share', run };
}

/** Each state in words, as the guest who asked reads it. */
const MINE: Record<MySwapRequest['state'], string> = {
	waiting: 'Waiting for an admin',
	expired: 'Nobody answered within 14 days',
	withdrawn: 'You withdrew this request',
	declined: 'The admin declined this request',
	/* Only a request an older Sift ended so: none is ended with nothing left now. */
	emptied: "The items you asked for aren't shared with you anymore, so Sift didn't send anything",
	open: 'Approved. Join the Swap in your own Sift',
	moving: 'In progress',
	done: 'Done',
	ended: 'The Swap ended before everything was sent'
};

/** Each state in words, as an admin reads it on the Swaps page. */
const EVERY: Record<Exclude<SwapRequestRow['state'], 'declined'>, string> = {
	waiting: 'Waiting for an answer',
	expired: 'Nobody answered within 14 days',
	withdrawn: 'Withdrawn',
	emptied: "The requested items aren't shared with the guest anymore, so there's nothing to send",
	open: "Approved. Waiting for the guest's Sift to join",
	moving: 'In progress',
	done: 'Done',
	ended: 'The Swap ended before everything was sent'
};

export function mineWords(state: MySwapRequest['state']): string {
	return MINE[state];
}

export function everyWords(row: Pick<SwapRequestRow, 'state'> & Partial<SwapRequestRow>): string {
	if (row.state !== 'declined') return EVERY[row.state];
	const who = row.declined_by_you ? 'You' : (row.declined_by ?? 'An admin');
	return `${who} declined this request`;
}

/** What a request asks for as a toast names it: its files by name, or where it names any thing,
 * the first by its kind and name and the rest counted, as its card says them. */
function askedNamed(row: Pick<SwapRequestRow, 'files'>): (string | ToastPiece)[] {
	const [first] = row.files.items;
	if (!first) return [REQUEST_WORDS.aSwap];
	if (row.files.items.every((one) => !isThing(one.kind))) {
		const named = row.files.items.map((file) => ({
			id: file.id,
			name: file.name ?? REQUEST_WORDS.unnamed(file)
		}));
		return filesNamed(named, row.files.total);
	}
	const kind = first.kind ?? 'asset';
	const one = first.name
		? [`${REQUEST_WORDS.the(first)} `, thing(kind, first.id, first.name)]
		: [REQUEST_WORDS.unnamed(first)];
	const more = row.files.total - 1;
	return more > 0 ? [...one, ` ${REQUEST_WORDS.andMore(more, true)}`] : one;
}

/** A guest's request as a toast names it: the guest and what was asked for, each a way there. */
function requestNamed(row: SwapRequestRow): (string | ToastPiece)[] {
	return [place(row.guest_name, USERS_HREF), "'s request for ", ...askedNamed(row)];
}

/** What a request just sent asks for, and what it left out because that waits already. */
export function sentToast(sent: MySwapRequest): (string | ToastPiece)[] {
	const waiting = sent.already_waiting ?? 0;
	const left = waiting > 0 ? [`. ${REQUEST_WORDS.leftOut(counted(waiting), waiting)}`] : [];
	return [REQUEST_WORDS.sent, ...askedNamed(sent), ...left];
}

/** What a Decline did, and to whom. */
export function declinedToast(row: SwapRequestRow): (string | ToastPiece)[] {
	return ['Declined ', ...requestNamed(row)];
}

/** What its Undo did. */
export function putBackToast(row: SwapRequestRow): (string | ToastPiece)[] {
	return [...requestNamed(row), ' is waiting for an answer again'];
}
