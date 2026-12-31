// SPDX-License-Identifier: AGPL-3.0-or-later
/*
 * A swap with another Sift, as its screens ask and read. Every state is the server's; whether the
 * code was compared is never stored, so a guest who reloads is shown it again.
 */

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { filesSaid } from '$lib/entity/entity-counts';
import { size } from '$lib/library/facts';
import { NOT_ENOUGH_TO_SAY, sayWindow } from '$lib/shell/when';
import { COPY as SITES } from '$lib/settings-ui/Sites.search';
import { thing, type ToastWords } from '$lib/components/common/toast-pieces';
import { leftOutPieces, namedFile } from './left-out';
import type {
	AddedFiles,
	GroupFiles,
	KeptOutFile,
	KeptOutFiles,
	RefusedFiles,
	SharedFiles,
	TokenRead
} from './wire';

/* `added_files`: of the files sent, how many the side receiving them has added; null where it
   has said no count (an older Sift). `done` only once every one is added. */
export type SwapDirection = components['schemas']['SwapDirection'];

/* `two_way` swaps say whether this side answered; a one-way swap leaves both directions null. */
/* `only`: in a swap one way from the guest to the host, 'receive' on the host and 'send' on the
   guest. */
/* `added_files` and `finished`: on the side that sends, what the other side says it has added,
   and whether all of it is; `ending`, ended and still adding what was received. */
export type SwapSession = components['schemas']['SwapSession'];

/** What Start starts: Send offers, Receive only takes theirs, Exchange does both. */
export type SwapWay = 'send' | 'receive' | 'exchange';

/** Whether the session sends and receives: an exchange, never a swap one way from the guest. */
export function isExchange(session: Pick<SwapSession, 'two_way' | 'only'>): boolean {
	return session.two_way === true && !session.only;
}
export type SwapStarted = components['schemas']['SwapStarted'];

/** What Swap again starts from: the way and the offer of the last swap with that device, never a
 *  file picked one by one. */
export type SwapAgain = components['schemas']['SwapAgain'];

export function swapAgainOf(device: string): Promise<SwapAgain> {
	return api.get<SwapAgain>(`/swap/partners/${encodeURIComponent(device)}/again`);
}

/** Whether Swap again can start at once: something to offer where it offers, a folder where it
 *  takes, and the tunnel it went through. Otherwise the Start form opens on that way. */
export function againReady(again: SwapAgain): again is SwapAgain & { tunnel_id: string } {
	if (!again.tunnel_id) return false;
	if (again.way !== 'receive' && again.chosen.length === 0) return false;
	return again.way === 'send' || !!again.dest_folder_id;
}

/** The line beside a token for one device. */
export function forWords(device: string, name: string | null | undefined): string {
	return `This token is for ${name || device} only. No other device can join with it.`;
}

/** Why Swap again still makes a token. */
export const TOKEN_STILL_NEEDED =
	'You still need to send a new token, because each token works only once.';
export type SwapJoined = components['schemas']['SwapJoined'];
export type SwapTunnel = components['schemas']['SwapTunnel'];
export type SwapDevice = components['schemas']['SwapDevice'];
export type OfferScreen = components['schemas']['OfferScreen'];
export type PersonRow = components['schemas']['PersonRow'];
export type HeldFile = components['schemas']['HeldFile'];
export type Chosen = components['schemas']['Chosen'];

// The POST paths are written in full: the reachability gate cannot follow a template.
const at = (id: string) => `/swap/sessions/${encodeURIComponent(id)}` as const;

/** With `receiveInto`, an exchange, or with `way` 'receive' a swap that only takes theirs; what
 *  is taken lands there. */
export function startSwap(
	chosen: Chosen[],
	tunnelId: string,
	shareBoxes: boolean,
	receiveInto: string | null = null,
	way: SwapWay = receiveInto ? 'exchange' : 'send',
	forDevice: string | null = null
): Promise<SwapStarted> {
	const takes = receiveInto ? { dest_folder_id: receiveInto } : {};
	const only = forDevice ? { for_device: forDevice } : {};
	const how =
		way === 'receive' ? { receive: true, chosen: [] } : way === 'exchange' ? { two_way: true } : {};
	return api.post<SwapStarted>('/swap/start', {
		body: { chosen, tunnel_id: tunnelId, share_boxes: shareBoxes, ...takes, ...how, ...only }
	});
}

/** The default tunnel for a swap: starting, joining and approving a request. */
export const DEFAULT_TUNNEL_KEY = 'swap.default_tunnel';

/** Said beside the chooser where the default cannot host and another tunnel is offered. */
export function defaultCannotHost(name: string, instead: string): string {
	return `Your default tunnel, ${name}, can't start a swap, so ${instead} is selected.`;
}

export function joinSwap(token: string, folderId: string, tunnelId: string): Promise<SwapJoined> {
	return api.post<SwapJoined>('/swap/join', {
		body: { token: tokenFrom(token), dest_folder_id: folderId, tunnel_id: tunnelId }
	});
}

export type SwapWeight = components['schemas']['SwapWeight'];

/** The server's read of the picks, as whoever pressed, with Hidden shut. */
export function weighPicks(chosen: Chosen[]): Promise<SwapWeight> {
	return api.post<SwapWeight>('/swap/weigh', { body: { chosen } });
}

export function weighAnswer(
	id: string,
	skipped: readonly number[],
	unticked: readonly string[] = [],
	skippedGroups: readonly string[] = [],
	ticked: readonly string[] = []
): Promise<SwapWeight> {
	return api.post<SwapWeight>(`/swap/sessions/${encodeURIComponent(id)}/weigh`, {
		body: answerBody(skipped, unticked, skippedGroups, ticked)
	});
}

/* `skipped_groups` goes only when a group other than a person is skipped, and `ticked` (files
   that only look like one here, taken anyway) only when one is. */
function answerBody(
	skipped: readonly number[],
	unticked: readonly string[],
	skippedGroups: readonly string[],
	ticked: readonly string[] = []
) {
	const groups = skippedGroups.length > 0 ? { skipped_groups: [...skippedGroups] } : {};
	const looks = ticked.length > 0 ? { ticked: [...ticked] } : {};
	return { skipped: [...skipped], unticked: [...unticked], ...groups, ...looks };
}

/** One group of the manifest, a page of its files at a time. */
export function groupFiles(
	id: string,
	key: string,
	offset = 0,
	limit = GROUP_PAGE
): Promise<GroupFiles> {
	return api.get<GroupFiles>(
		`/swap/sessions/${encodeURIComponent(id)}/groups/${encodeURIComponent(key)}/files`,
		{ query: { offset, limit } }
	);
}

/** How many files a group's page asks for. */
export const GROUP_PAGE = 100;

/** A page of the offered files under more than one of the people offered. */
export function sharedFiles(id: string, offset = 0): Promise<SharedFiles> {
	return api.get<SharedFiles>(`/swap/sessions/${encodeURIComponent(id)}/shared-files`, {
		query: { offset, limit: GROUP_PAGE }
	});
}

/** A page of the files that couldn't be imported, past the ones the session itself names. */
export function refusedFiles(id: string, offset = 0): Promise<RefusedFiles> {
	return api.get<RefusedFiles>(`/swap/sessions/${encodeURIComponent(id)}/refused-files`, {
		query: { offset, limit: GROUP_PAGE }
	});
}

/** A page of the files a running swap has added to this library so far. */
export function addedFiles(id: string, offset = 0): Promise<AddedFiles> {
	return api.get<AddedFiles>(`/swap/sessions/${encodeURIComponent(id)}/added-files`, {
		query: { offset, limit: GROUP_PAGE }
	});
}

/** A page of the files the picks leave out by a mark on something else (`left_out_other`). */
export function leftOutFiles(chosen: Chosen[], offset = 0): Promise<KeptOutFiles> {
	return api.post<KeptOutFiles>('/swap/weigh/left-out', {
		body: { chosen },
		query: { offset, limit: GROUP_PAGE }
	});
}

/** A page of a count's files that could not be read. */
export const LIST_UNREAD = "The list couldn't be loaded. Try again.";

/** Who a pasted token is from and how long it is good for, read without dialling. */
export function readToken(token: string): Promise<TokenRead> {
	return api.post<TokenRead>('/swap/token/read', { body: { token: tokenFrom(token) } });
}

/** A guest cut off dials again now rather than at its next try. */
export function retrySwap(id: string): Promise<SwapSession> {
	return api.post<SwapSession>(`/swap/sessions/${encodeURIComponent(id)}/retry`);
}

export function readSession(id: string): Promise<SwapSession> {
	return api.get<SwapSession>(at(id));
}

/* A two-way guest's They match says what it sends (`offering`). */
export function answerCode(
	id: string,
	match: boolean,
	offering?: { chosen: Chosen[]; shareBoxes: boolean }
): Promise<SwapSession> {
	const sends = offering ? { chosen: offering.chosen, share_boxes: offering.shareBoxes } : {};
	return api.post<SwapSession>(`/swap/sessions/${encodeURIComponent(id)}/code`, {
		body: { match, ...sends }
	});
}

export function takeOffer(
	id: string,
	skipped: readonly number[],
	unticked: readonly string[] = [],
	skippedGroups: readonly string[] = [],
	ticked: readonly string[] = []
): Promise<SwapSession> {
	return api.post<SwapSession>(`/swap/sessions/${encodeURIComponent(id)}/take`, {
		body: answerBody(skipped, unticked, skippedGroups, ticked)
	});
}

/** One swap that has ended, as the list of past swaps draws it. */
export type RunningSwap = components['schemas']['RunningSwap'];
export type RunningSwaps = components['schemas']['RunningSwaps'];

/** A page of the swaps started and not ended, whichever admin or browser opened them, newest first. */
export function runningSwaps(offset: number, limit: number): Promise<RunningSwaps> {
	return api.get<RunningSwaps>('/swap/running', { query: { offset, limit } });
}

export type PastSwap = components['schemas']['PastSwap'];
export type PastSwaps = components['schemas']['PastSwaps'];

/** A page of the swaps that have ended, newest first. */
export function pastSwaps(offset: number, limit: number): Promise<PastSwaps> {
	return api.get<PastSwaps>('/swap/past', {
		query: { offset, limit }
	});
}

export function endSwap(id: string): Promise<SwapSession> {
	return api.post<SwapSession>(`/swap/sessions/${encodeURIComponent(id)}/end`);
}

export type SwapRefusal = components['schemas']['SwapRefusal'];

export type RefusalSubject = 'asset' | 'person' | 'site' | 'tag' | 'folder';

/** Where one thing stands with swaps, without changing it: what a menu row reads first. */
export function keptFromSwaps(subject: RefusalSubject, id: string): Promise<SwapRefusal> {
	return api.get<SwapRefusal>(
		`/swap/keep-out/${encodeURIComponent(subject)}/${encodeURIComponent(id)}`
	);
}

export function setKeptFromSwaps(
	subject: RefusalSubject,
	id: string,
	keptOut: boolean
): Promise<SwapRefusal> {
	return api.put<SwapRefusal>(
		`/swap/keep-out/${encodeURIComponent(subject)}/${encodeURIComponent(id)}`,
		{ body: { kept_out: keptOut } }
	);
}

/* As the server's `HeldFrom`, `HeldFaces` and `SwapPartner` (swap/models.py), typed here until
   the generated schema carries `devices` and the partners. */
export type HeldFrom = components['schemas']['HeldFrom'];
export type HeldFaces = components['schemas']['HeldFaces'];

/** A device met in a swap whose code both people said matches; `name` is the one given here. */
export type SwapPartner = components['schemas']['SwapPartner'];

export function swapPartners(): Promise<SwapPartner[]> {
	return api.get<SwapPartner[]>('/swap/partners');
}

/** Give a met device a name; null or blank takes its name away. */
export function namePartner(device: string, name: string | null): Promise<SwapPartner> {
	return api.put<SwapPartner>(`/swap/partners/${encodeURIComponent(device)}`, {
		body: { name }
	});
}

export function forgetPartner(device: string): Promise<void> {
	return api.del<void>(`/swap/partners/${encodeURIComponent(device)}`);
}

/** How often and when: "3 swaps, the last 2 days ago". */
export function partnerWords(partner: SwapPartner, said: (at: number) => string): string {
	const swaps = partner.swaps === 1 ? '1 swap' : `${partner.swaps.toLocaleString()} swaps`;
	return partner.swaps === 1
		? `${swaps}, ${said(partner.last_at)}`
		: `${swaps}, the last ${said(partner.last_at)}`;
}

export function heldFaces(personId: string): Promise<HeldFaces> {
	return api.get<HeldFaces>(`/swap/people/${encodeURIComponent(personId)}/held-faces`);
}

export function addHeldFaces(personId: string): Promise<HeldFaces> {
	return api.post<HeldFaces>(`/swap/people/${encodeURIComponent(personId)}/held-faces`);
}

export function swapTunnels(): Promise<SwapTunnel[]> {
	return api.get<SwapTunnel[]>('/swap/tunnels');
}

export function swapDevice(): Promise<SwapDevice> {
	return api.get<SwapDevice>('/swap/device');
}

export function resetDevice(): Promise<SwapDevice> {
	return api.post<SwapDevice>('/swap/device/reset');
}

/* The host a guest joined, as its token named it, for "Reaching ..." before the hello names it.
   Kept for the tab's life only. */
const hostsJoined = new Map<string, string>();

export function rememberHost(sessionId: string, device: string | null): void {
	if (device) hostsJoined.set(sessionId, device);
}

export function hostJoined(sessionId: string): string | null {
	return hostsJoined.get(sessionId) ?? null;
}

/** A pasted token as ONE string: every run of white space removed. */
export function tokenFrom(pasted: string): string {
	return pasted.replace(/\s+/g, '');
}

export function canHostWords(canHost: boolean | null | undefined): string {
	if (canHost === true) return 'Can start a swap';
	if (canHost === false) return SITES.tunnels.hosting.cannot;
	return SITES.tunnels.hosting.untried;
}

/**
 * From the session's own measured rate, else `NOT_ENOUGH_TO_SAY` through `sayWindow`, as every
 * estimate.
 */
export function timeLeft(
	session: Pick<SwapSession, 'rate_bps' | 'wanted_bytes' | 'sent_bytes'>
): string {
	return leftWords(secondsLeft(session.rate_bps, session.wanted_bytes, session.sent_bytes));
}

function secondsLeft(
	rate: number | null | undefined,
	wanted: number | null | undefined,
	moved: number
): number | null {
	const measured = (rate ?? 0) > 0 && wanted !== null && wanted !== undefined;
	return measured ? (Math.max(0, (wanted ?? 0) - moved) * 8) / (rate ?? 1) : null;
}

function leftWords(seconds: number | null): string {
	const said = sayWindow(seconds, seconds);
	if (said === NOT_ENOUGH_TO_SAY) return said;
	return `${said.charAt(0).toUpperCase()}${said.slice(1)} left`;
}

/** Both ways: as long as the slower direction moving. */
export function timeLeftBothWays(session: Pick<SwapSession, 'sending' | 'receiving'>): string {
	const moving = [session.sending, session.receiving].filter((one): one is SwapDirection =>
		Boolean(one?.moving && !one.done)
	);
	if (moving.length === 0) return NOT_ENOUGH_TO_SAY;
	const lefts = moving.map((one) => secondsLeft(one.rate_bps, one.wanted_bytes, one.bytes));
	if (lefts.some((one) => one === null)) return NOT_ENOUGH_TO_SAY;
	return leftWords(Math.max(...(lefts as number[])));
}

/* `compared` is the one fact the server lacks. THE CODE COMES BEFORE THE OFFER on both sides. */
export type Stage =
	| 'token'
	| 'connecting'
	| 'code'
	| 'waiting-for-them'
	| 'offer'
	| 'starting'
	| 'progress'
	| 'cut-off'
	| 'ended';

export function stageOf(session: SwapSession, compared: boolean, took = false): Stage {
	switch (session.state) {
		case 'done':
		case 'ended':
		case 'failed':
			return 'ended';
		case 'transferring':
			return session.two_way && answering(session, took) ? 'offer' : 'progress';
		case 'cut_off':
			return 'cut-off';
		case 'waiting':
			return session.role === 'host' && session.token ? 'token' : 'connecting';
	}
	if (!session.code) return 'connecting';
	if (!compared) return 'code';
	if (session.two_way) return answering(session, took) ? 'offer' : 'progress';
	if (session.role === 'guest' && session.state === 'offered' && session.offer) {
		return took ? 'starting' : 'offer';
	}
	return 'waiting-for-them';
}

function answering(session: SwapSession, took: boolean): boolean {
	return Boolean(session.offer) && !session.answered && !took;
}

export function isLive(session: SwapSession | null): boolean {
	return session !== null && !['done', 'ended', 'failed'].includes(session.state);
}

/** A guest cut off that asks for a new token. Its dials go on, unless a pasted token missed. */
export function gaveUp(
	session: Partial<Pick<SwapSession, 'role' | 'state' | 'retry_at'>>
): boolean {
	return session.role === 'guest' && session.state === 'cut_off' && !session.retry_at;
}

/** A tunnel cut off: not ended, what the guest's Sift does about it, and what to do when it can't.
 * No time is said: the waits are the server's, and a dial can take longer than another. */
export function cutOffWords(
	session: Pick<SwapSession, 'role'> &
		Partial<Pick<SwapSession, 'state' | 'retry_at' | 'token' | 'token_missed'>>
): string {
	if (session.role === 'host') {
		return session.token
			? 'The connection was lost, so send the new token below to the other person to paste in place of the old one.'
			: "The connection was lost, and a new token to send appears here if the other person's Sift can't rejoin.";
	}
	if (gaveUp(session) && session.token_missed) {
		return "The token you pasted didn't reach the other person's Sift. Ask the other person for the token on the other person's screen now, then paste that token here.";
	}
	if (gaveUp(session)) {
		return "The connection was lost, and Sift is still trying to reach the other person. To rejoin sooner, ask the other person for the token on the other person's screen now, then paste that token here.";
	}
	return 'The connection was lost. Sift keeps trying to reach the other person, and asks you for a new token if that takes a few minutes.';
}

/** What a cut-off swap leaves in place, each side's files in that side's own library. The host's
 *  `kept_files` counts files it sent, so its words read what each side says it has added. `count` is
 *  how many are here, which `addedFiles` lists. */
export function keptFiles(
	session: Pick<
		SwapSession,
		'role' | 'two_way' | 'kept_files' | 'added_files' | 'sending' | 'receiving'
	>
): { count: number; here: string; there: string } {
	const host = session.role === 'host';
	const mine = host ? session.receiving?.added_files : session.kept_files;
	const theirs = host
		? session.two_way
			? session.sending?.added_files
			: session.added_files
		: null;
	const stays = (files: number | null | undefined, library: string) =>
		files
			? files === 1
				? `The file already added to ${library} stays there.`
				: `The ${files.toLocaleString()} files already added to ${library} stay there.`
			: '';
	return {
		count: mine ?? 0,
		here: stays(mine, 'your library'),
		there: stays(theirs, "the other person's library")
	};
}

/** In the reason's own words; an unknown reason is said as it came. */
const bothSides = (words: string) => ({ host: words, guest: words });

/* Ends before anything could move, the same whichever way the swap went, by who reads them. */
const ENDED_BEFORE: Record<string, { host: string; guest: string }> = {
	older: {
		host: "The other person's Sift can't send files back, so nothing was sent. Ask the other person to update Sift, or start a swap that only sends.",
		guest:
			"The other person's Sift can't send files back, so nothing was sent. Ask the other person to update Sift, or start a swap that only sends."
	},
	/* The two Sifts speak different versions of a swap: which side needs updating. */
	'theirs older': {
		host: "The other person's Sift is older than yours, so nothing was sent. Ask the other person to update Sift, then swap again.",
		guest:
			"The other person's Sift is older than yours, so nothing was sent. Ask the other person to update Sift, then swap again."
	},
	'mine older': {
		host: "Your Sift is older than the other person's, so nothing was sent. Update Sift, then swap again.",
		guest:
			"Your Sift is older than the other person's, so nothing was sent. Update Sift, then swap again."
	},
	/* Their Sift turned the token down: a token of a swap it has ended, or of another one. */
	'not taken': {
		host: "The other person's Sift didn't accept that token, so nothing was sent.",
		guest:
			"The other person's Sift didn't accept that token, so nothing was sent. The token may be from a swap that has ended, so ask for the one on the other person's screen now."
	},
	/* The joining dial never got through, so no connection was ever made. */
	'not reached': bothSides(
		"Sift couldn't reach the other person's Sift, so nothing was sent. Join again with the token on the other person's screen."
	),
	'tunnel down': bothSides(
		"Your tunnel couldn't carry the swap, so nothing was sent. Check your tunnel in Settings > Sites and Tunnels, then join again."
	),
	/* Swap again: another device than the one it was for tried its token. */
	'other guest': {
		host: 'A different device tried to join this swap, so Sift refused the device and sent nothing. Swap again to get a new token.',
		guest: "The other person's Sift didn't accept that token, so nothing was sent."
	},
	/* The key was there at the press and could not be opened when the task came to sign with it. */
	'device key': {
		host: "Sift couldn't open the key for your device id, so nothing was sent. Try the swap again.",
		guest: "Sift couldn't open the key for your device id, so nothing was sent. Try the swap again."
	},
	/* Each joining is a guess at the code, so a token tried too often ends the swap. */
	tried: {
		host: 'The token was tried too often, so nothing was sent. Start a new swap.',
		guest:
			'That token was tried too often, so nothing was sent. Ask the other person to start a new swap.'
	}
};

export function endedWords(session: SwapSession): string {
	const before = session.end_reason ? ENDED_BEFORE[session.end_reason] : undefined;
	if (before) return session.role === 'host' ? before.host : before.guest;
	if (session.only) return endedOneWayBack(session);
	if (session.two_way) return endedBothWays(session);
	const moved = session.sent_files;
	const verb = session.role === 'host' ? 'sent' : 'received';
	const files = moved === 1 ? '1 file' : `${moved.toLocaleString()} files`;
	switch (session.end_reason) {
		case 'done':
			return moved === 0
				? 'The swap is finished, and nothing needed to be sent.'
				: `The swap is finished: ${files} ${verb}.`;
		case 'ended by you':
			return `You ended the swap. ${files} ${verb}.`;
		case 'ended by them':
			return `The other person ended the swap. ${files} ${verb}.`;
		case 'lost':
			return `The connection was lost. ${files} ${verb}.`;
		case 'refused':
			return "The codes didn't match, so nothing was sent.";
		case 'wrong device':
			return 'A different device answered the token, so nothing was sent.';
		case 'expired':
			return 'The token ran out before anyone joined, so nothing was sent. Start a new swap to get another token.';
		case 'used':
			return 'That token has been used already, so nothing was sent. Ask the other person to start a new swap.';
		case 'disk full':
			return 'The swap stopped because this device ran out of disk space. Free some space, then swap again.';
		default:
			return session.end_reason ? `The swap ended: ${session.end_reason}.` : 'The swap ended.';
	}
}

/** What the sender says: the files sent, and beside them the files the other side says it has
 *  accepted, which is added to its library and nothing less. A side that says no count (an older
 *  Sift) leaves it out rather than claim it. */
export function sentWords(sent: number, added: number | null | undefined, wanted: number): string {
	const said = `${sent.toLocaleString()} of ${wanted.toLocaleString()} files sent`;
	return added === null || added === undefined
		? said
		: `${said}, ${added.toLocaleString()} added to the other person's library`;
}

/** Every file sent, and the other side still adding them: what the sender waits for, in place of
 *  a time left. Null while files are still going, or once they are all added. */
export function addingWords(
	session: Pick<SwapSession, 'sent_files' | 'wanted_files'> & { finished?: boolean }
): string | null {
	const sentAll = session.wanted_files > 0 && session.sent_files >= session.wanted_files;
	return sentAll && !session.finished
		? "Waiting for the other person's Sift to add what you sent"
		: null;
}

/** End pressed, and what the receipt still waits for: files received whole are added first, and a
 *  side that sent hears how many of its files the other side kept. */
export function endingWords(session: Pick<SwapSession, 'role' | 'two_way' | 'only'>): string {
	if (isExchange(session)) {
		return 'Both sides are adding the files received whole before the exchange ends.';
	}
	const sends = session.only ? session.only === 'send' : session.role === 'host';
	return sends
		? "Waiting for the other person's Sift to add what you sent before the swap ends."
		: 'Adding the files you received to your library before the swap ends.';
}

/** Received counts a whole checked file, filed counts one landed; `received` is null once ended. */
export function receivedWords(
	received: number | null | undefined,
	filed: number,
	wanted: number
): string {
	const of = `of ${wanted.toLocaleString()} files received`;
	if (received === null || received === undefined) return `${filed.toLocaleString()} ${of}`;
	return `${received.toLocaleString()} ${of}, ${filed.toLocaleString()} added to your library`;
}

function sentAndReceived(sent: number, received: number): string {
	const files = sent === 1 ? '1 file' : `${sent.toLocaleString()} files`;
	return `${files} sent and ${received.toLocaleString()} received`;
}

/* One way from the guest to the host: the one way's words, with its files and its verb. */
function endedOneWayBack(session: SwapSession): string {
	const sends = session.only === 'send';
	return endedWords({
		...session,
		two_way: false,
		only: null,
		role: sends ? 'host' : 'guest',
		sent_files: (sends ? session.sending : session.receiving)?.files ?? 0
	});
}

function endedBothWays(session: SwapSession): string {
	const both = sentAndReceived(session.sending?.files ?? 0, session.receiving?.files ?? 0);
	switch (session.end_reason) {
		case 'done':
			return `The exchange is finished: ${both}.`;
		case 'ended by you':
			return `You ended the exchange. ${both}.`;
		case 'ended by them':
			return `The other person ended the exchange. ${both}.`;
		case 'lost':
			return `The connection was lost. ${both}.`;
		default:
			return endedWords({ ...session, two_way: false });
	}
}

/**
 * One Swap folder in the chosen folder, by People and Sites; with the session's short id once there
 * is one.
 */
export function landingWords(
	folder: string,
	shortId?: string,
	noun: 'swap' | 'exchange' = 'swap'
): string {
	const parent = shortId ? `Swap-${shortId}` : `a new folder for this ${noun}`;
	return `Files you receive are saved in ${parent} inside ${folder}, in folders named for their people and Sites.`;
}

export type LeftOut = components['schemas']['LeftOut'];

/** One sentence a line, each thing in it by name; many files are counted, and `leftOutFiles` lists
 *  them. `one` is the only other file, as the server names it. */
export function leftOutWords(
	named: readonly LeftOut[],
	other: number,
	one: KeptOutFile | null = null
): ToastWords[] {
	const lines: ToastWords[] = named.map((pick) => {
		const link = thing(pick.kind, pick.id, pick.name);
		if (pick.kind === 'asset') return [...leftOutPieces(link, { mark: pick.mark, by: [] }), '.'];
		const mark = pick.mark === 'local' ? 'is kept local' : 'is kept out of swaps';
		const files = `${filesSaid(pick.files)} ${pick.files === 1 ? "isn't" : "aren't"} offered.`;
		return [link, ` ${mark}: ${files}`];
	});
	if (other === 1) {
		const unnamed = named.length > 0 ? 'One more file' : 'One file';
		lines.push([
			...(one ? leftOutPieces(namedFile(one, unnamed), one) : leftOutPieces(unnamed, { by: [] })),
			'.'
		]);
	} else if (other > 1) {
		const lead = named.length > 0 ? `Another ${filesSaid(other)}` : filesSaid(other);
		lines.push(
			`${lead} aren't offered, because the files or something the files are filed under is kept local or kept out of swaps.`
		);
	}
	return lines;
}

/** Why a saved filter picked offers no files, one line each. */
export function tooLongWords(filters: SwapWeight['too_long'] | undefined): string[] {
	return (filters ?? []).map(({ name, past, most }) => {
		const cap = most.toLocaleString();
		if (past === 'value')
			return `The saved filter "${name}" has a value longer than ${cap} characters, the most a search can hold. Shorten the value in the saved filter to send the files.`;
		return `The saved filter "${name}" has more than ${cap} filters, the most a search can hold. Remove some filters from the saved filter to send the files.`;
	});
}

/**
 * Why Start is off, the screen's own rule: a send-only swap of no files has nothing to send; an
 * exchange still receives; fingerprints go without files; before the weigh, as it was.
 */
export function startBlocked(
	weight: Pick<SwapWeight, 'files'> | null,
	chosen: readonly Chosen[],
	both: boolean
): string | null {
	if (weight === null || weight.files > 0 || both) return null;
	if (chosen.some((one) => one.kind === 'facial_fingerprints')) return null;
	return "None of what you picked can be sent, so there's nothing to start.";
}

/** The figure above Start, or what a swap of no files means for this kind. */
export function sendingWords(
	weight: Pick<SwapWeight, 'files' | 'bytes'>,
	chosen: readonly Chosen[],
	both: boolean
): string {
	if (weight.files > 0) return `You would send ${filesAndSize(weight.files, weight.bytes)}.`;
	const blocked = startBlocked(weight, chosen, both);
	if (blocked) return blocked;
	if (chosen.some((one) => one.kind === 'facial_fingerprints')) {
		return 'You would send facial fingerprints and no files.';
	}
	return 'You would send no files, and still receive what the other person sends.';
}

export type SwapRoom = components['schemas']['SwapRoom'];

/** Whether what Take would bring fits, on the drive with the least to spare: the same drive and
 *  the same words the server refuses Take with when it does not. */
export function roomWords(room: SwapRoom): string {
	const where = room.folder
		? `the disk the folder "${room.folder}" is on`
		: "the disk where Sift keeps received files until they're added to your library";
	const spare = room.spare ? `, ${size(room.spare)} always left free` : '';
	const figures = `${size(room.needed - (room.spare ?? 0)) ?? '0 B'} needed${spare}, ${size(room.free) ?? '0 B'} free`;
	return room.fits
		? `There's room on ${where}: ${figures}.`
		: `There isn't enough free space on ${where} for these files: ${figures}. Take fewer, or free some space.`;
}

export function filesAndSize(files: number, bytes: number): string {
	const counted = files === 1 ? '1 file' : `${files.toLocaleString()} files`;
	const weight = size(bytes);
	return weight ? `${counted}, ${weight}` : counted;
}

/** Grouped here too, so a copied id and a read-aloud one agree. */
export function inFours(id: string): string {
	const bare = id.replace(/[^A-Za-z0-9]/g, '').toUpperCase();
	return (bare.match(/.{1,4}/g) ?? []).join('-');
}
