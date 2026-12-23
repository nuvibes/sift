// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A guest's requests for a swap into their own Sift, and an admin's answers: the calls, and every
 * word the act, its question and the Requests page put on screen. A refusal's words are the
 * server's.
 */

import { api } from '$lib/api/client';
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

/** Requests read at a time, and the most the server hands over in one answer. */
export const REQUESTS_A_PAGE = 20;
const MOST_A_PAGE = 200;

export function askForSwap(assetIds: string[], things: AskedThing[] = []): Promise<MySwapRequest> {
	return api.post<MySwapRequest>('/swap/requests', { body: { asset_ids: assetIds, things } });
}

/** The first `wanted` requests, at least a page of them, in as few answers as hold them; with
 * `holding`, as many more as it takes to reach that one. */
async function readTo<T extends { id: string }>(
	path: Parameters<typeof api.get>[0],
	wanted: number,
	holding?: string
): Promise<RequestPage<T>> {
	const upTo = Math.max(REQUESTS_A_PAGE, wanted);
	const found = new Map<string, T>();
	let offset = 0;
	for (;;) {
		const limit = upTo > offset ? Math.min(MOST_A_PAGE, upTo - offset) : MOST_A_PAGE;
		const page = await api.get<RequestPage<T>>(path, { query: { limit, offset } });
		for (const one of page.items) found.set(one.id, one);
		offset += limit;
		const reached = holding === undefined || found.has(holding);
		if (offset >= page.total || (offset >= upTo && reached)) {
			return { items: [...found.values()], total: page.total };
		}
	}
}

export function myRequests(wanted = 0, holding?: string): Promise<RequestPage<MySwapRequest>> {
	return readTo<MySwapRequest>('/swap/requests/mine', wanted, holding);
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
	const limit = Math.min(MOST_A_PAGE, Math.max(REQUESTS_A_PAGE, wanted));
	return api.get<RequestPage<GuestSent>>('/swap/sent', { query: { limit, offset: 0 } });
}

/** The next files one guest was sent, newest first. */
export function sentToGuest(guestId: string, offset: number): Promise<SentFiles> {
	return api.get<SentFiles>(`/swap/sent/${encodeURIComponent(guestId)}`, { query: { offset } });
}

export function withdrawRequest(id: string): Promise<void> {
	return api.post<void>(`/swap/requests/${encodeURIComponent(id)}/withdraw`);
}

export function everyRequest(wanted = 0, holding?: string): Promise<RequestPage<SwapRequestRow>> {
	return readTo<SwapRequestRow>('/swap/requests', wanted, holding);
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
	person: ['person', 'people'],
	site: ['Site', 'Sites'],
	tag: ['tag', 'tags'],
	folder: ['folder', 'folders'],
	collection: ['Collection', 'Collections'],
	photo_set: ['Photo Set', 'Photo Sets'],
	song: ['song', 'songs']
};
type Asked = Pick<RequestedFile, 'media_type'> & { kind?: string };
const isThing = (kind: string | undefined): kind is ThingKind =>
	kind !== undefined && kind in THING_WORDS;
const kindOf = (asked: Asked) =>
	isThing(asked.kind) ? THING_WORDS[asked.kind][0] : (KINDS[asked.media_type ?? ''] ?? 'file');

export const REQUEST_WORDS = {
	act: 'Ask for a swap',
	askTitle: (n: number, name: string | null = null) =>
		`Ask for ${n > 1 ? files(n) : oneFile(name)} in a swap?`,
	askWhat: (n: number, name: string | null = null) =>
		`Ask the admin to send ${n > 1 ? `these ${files(n)}` : oneFile(name)} to your own Sift. After your request is approved, join the swap with the token shown under Requests.`,
	/** One thing by its kind and name, or several of one kind counted. */
	askThingsTitle: (kind: ThingKind, names: string[]) =>
		names.length === 1
			? `Ask for the ${THING_WORDS[kind][0]} "${names[0]}" in a swap?`
			: `Ask for ${counted(names.length)} ${THING_WORDS[kind][1]} in a swap?`,
	askThingsWhat: (kind: ThingKind, names: string[]) => {
		const [one, many] = THING_WORDS[kind];
		const alone = names.length === 1;
		const these = alone ? `the ${one} "${names[0]}"` : `these ${counted(names.length)} ${many}`;
		const as = alone ? `the ${one} is` : `the ${many} are`;
		return `Ask the admin to send every file of ${these} shared with you, as ${as} when the admin approves. After your request is approved, join the swap with the token shown under Requests.`;
	},
	ask: 'Send request',
	/** Said before what was asked for, by name. */
	sent: 'Request sent for ',
	/** What was left out because it already waits in another request of the asker. */
	leftOut: (said: string, n: number) =>
		`${said} of the things you chose ${n === 1 ? 'was' : 'were'} left out, because ${n === 1 ? 'that one already waits' : 'those already wait'} in another request of yours.`,
	notSent: "The request couldn't be sent",
	show: 'Show requests',
	title: 'Requests',
	mineEmpty:
		'You have no requests. To send one, press Ask for a swap in the menu of a file, a person, a tag or any other thing.',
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
			? `Approve leaves out the file ${guest} was already sent. To send that file again, tick Send again.`
			: `Approve leaves out the ${counted(n)} files ${guest} was already sent. To send those files again, tick Send again.`,
	sentFailed: "Sift couldn't read which files were already sent.",
	deleted: (n: number, guest: string) =>
		n === 1
			? `A thing ${guest} asked for has been deleted since`
			: `${counted(n)} things ${guest} asked for have been deleted since`,
	/* None left to name: the line under it says so. */
	aSwap: 'a swap',
	each: 'Show each',
	unshared: (guest: string) => `no longer shared with ${guest}`,
	noneFrom: (guest: string) => `Nothing ${guest} asked for is in your library now.`,
	noneOfYours: 'Nothing you asked for is shared with you now.',
	isNoLongerShared: (guest: string) => `is no longer shared with ${guest}`,
	noLongerShared: (n: number, of: number, guest: string, things = false) =>
		n === of
			? `Nothing ${guest} asked for is shared with ${guest} now`
			: `${counted(n)} of these ${things ? 'things' : 'files'} are no longer shared with ${guest}`,
	tunnel: 'Choose the tunnel the swap goes through when you approve a request.',
	sentTitle: 'Sent to guests',
	sentWhy:
		"The files each guest was sent in the swaps you approved for that guest. A swap you started yourself isn't listed here, because that swap records no guest.",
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
	expired: 'No answer came within 14 days',
	withdrawn: 'You withdrew this request',
	declined: 'The admin declined this request',
	/* Only a request an older Sift ended so: none is ended with nothing left now. */
	emptied: 'Nothing you asked for was shared with you any more, so nothing was sent',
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
	emptied: 'Nothing left to send, because nothing asked for was shared with the guest any more',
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
