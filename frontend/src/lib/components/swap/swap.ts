// SPDX-License-Identifier: AGPL-3.0-or-later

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

export type SwapDirection = components['schemas']['SwapDirection'];

export type SwapSession = components['schemas']['SwapSession'];

export type SwapWay = 'send' | 'receive' | 'exchange';

export function isExchange(session: Pick<SwapSession, 'two_way' | 'only'>): boolean {
	return session.two_way === true && !session.only;
}
export type SwapStarted = components['schemas']['SwapStarted'];

export type SwapAgain = components['schemas']['SwapAgain'];

export function swapAgainOf(device: string): Promise<SwapAgain> {
	return api.get<SwapAgain>(`/swap/partners/${encodeURIComponent(device)}/again`);
}

export function againReady(again: SwapAgain): again is SwapAgain & { tunnel_id: string } {
	if (!again.tunnel_id) return false;
	if (again.way !== 'receive' && again.chosen.length === 0) return false;
	return again.way === 'send' || !!again.dest_folder_id;
}

export function forWords(device: string, name: string | null | undefined): string {
	return `Only ${name || device} can use this token.`;
}

export const TOKEN_STILL_NEEDED =
	'You still need to send a new token, because each one only works once.';
export type SwapJoined = components['schemas']['SwapJoined'];
export type SwapTunnel = components['schemas']['SwapTunnel'];
export type SwapDevice = components['schemas']['SwapDevice'];
export type OfferScreen = components['schemas']['OfferScreen'];
export type PersonRow = components['schemas']['PersonRow'];
export type HeldFile = components['schemas']['HeldFile'];
export type Chosen = components['schemas']['Chosen'];

const at = (id: string) => `/swap/sessions/${encodeURIComponent(id)}` as const;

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

export const DEFAULT_TUNNEL_KEY = 'swap.default_tunnel';

export function defaultCannotHost(name: string, instead: string): string {
	return `Your default tunnel, ${name}, can't start a Swap, so ${instead} is selected.`;
}

export function joinSwap(token: string, folderId: string, tunnelId: string): Promise<SwapJoined> {
	return api.post<SwapJoined>('/swap/join', {
		body: { token: tokenFrom(token), dest_folder_id: folderId, tunnel_id: tunnelId }
	});
}

export type SwapWeight = components['schemas']['SwapWeight'];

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

export const GROUP_PAGE = 100;

export function sharedFiles(id: string, offset = 0): Promise<SharedFiles> {
	return api.get<SharedFiles>(`/swap/sessions/${encodeURIComponent(id)}/shared-files`, {
		query: { offset, limit: GROUP_PAGE }
	});
}

export function refusedFiles(id: string, offset = 0): Promise<RefusedFiles> {
	return api.get<RefusedFiles>(`/swap/sessions/${encodeURIComponent(id)}/refused-files`, {
		query: { offset, limit: GROUP_PAGE }
	});
}

export function addedFiles(id: string, offset = 0): Promise<AddedFiles> {
	return api.get<AddedFiles>(`/swap/sessions/${encodeURIComponent(id)}/added-files`, {
		query: { offset, limit: GROUP_PAGE }
	});
}

export function leftOutFiles(chosen: Chosen[], offset = 0): Promise<KeptOutFiles> {
	return api.post<KeptOutFiles>('/swap/weigh/left-out', {
		body: { chosen },
		query: { offset, limit: GROUP_PAGE }
	});
}

export const LIST_UNREAD = "Sift couldn't load the list. Try again.";

export function readToken(token: string): Promise<TokenRead> {
	return api.post<TokenRead>('/swap/token/read', { body: { token: tokenFrom(token) } });
}

export function retrySwap(id: string): Promise<SwapSession> {
	return api.post<SwapSession>(`/swap/sessions/${encodeURIComponent(id)}/retry`);
}

export function readSession(id: string): Promise<SwapSession> {
	return api.get<SwapSession>(at(id));
}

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

export type RunningSwap = components['schemas']['RunningSwap'];
export type RunningSwaps = components['schemas']['RunningSwaps'];

export function runningSwaps(offset: number, limit: number): Promise<RunningSwaps> {
	return api.get<RunningSwaps>('/swap/running', { query: { offset, limit } });
}

export type PastSwap = components['schemas']['PastSwap'];
export type PastSwaps = components['schemas']['PastSwaps'];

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

export type HeldFrom = components['schemas']['HeldFrom'];
export type HeldFaces = components['schemas']['HeldFaces'];

export type SwapPartner = components['schemas']['SwapPartner'];

export function swapPartners(): Promise<SwapPartner[]> {
	return api.get<SwapPartner[]>('/swap/partners');
}

export function namePartner(device: string, name: string | null): Promise<SwapPartner> {
	return api.put<SwapPartner>(`/swap/partners/${encodeURIComponent(device)}`, {
		body: { name }
	});
}

export function forgetPartner(device: string): Promise<void> {
	return api.del<void>(`/swap/partners/${encodeURIComponent(device)}`);
}

export function partnerWords(partner: SwapPartner, said: (at: number) => string): string {
	const swaps = partner.swaps === 1 ? '1 swap' : `${partner.swaps.toLocaleString()} Swaps`;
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

const hostsJoined = new Map<string, string>();

export function rememberHost(sessionId: string, device: string | null): void {
	if (device) hostsJoined.set(sessionId, device);
}

export function hostJoined(sessionId: string): string | null {
	return hostsJoined.get(sessionId) ?? null;
}

export function tokenFrom(pasted: string): string {
	return pasted.replace(/\s+/g, '');
}

export function canHostWords(canHost: boolean | null | undefined): string {
	if (canHost === true) return 'Can start a Swap';
	if (canHost === false) return SITES.tunnels.hosting.cannot;
	return SITES.tunnels.hosting.untried;
}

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

export function timeLeftBothWays(session: Pick<SwapSession, 'sending' | 'receiving'>): string {
	const moving = [session.sending, session.receiving].filter((one): one is SwapDirection =>
		Boolean(one?.moving && !one.done)
	);
	if (moving.length === 0) return NOT_ENOUGH_TO_SAY;
	const lefts = moving.map((one) => secondsLeft(one.rate_bps, one.wanted_bytes, one.bytes));
	if (lefts.some((one) => one === null)) return NOT_ENOUGH_TO_SAY;
	return leftWords(Math.max(...(lefts as number[])));
}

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

export function gaveUp(
	session: Partial<Pick<SwapSession, 'role' | 'state' | 'retry_at'>>
): boolean {
	return session.role === 'guest' && session.state === 'cut_off' && !session.retry_at;
}

export function cutOffWords(
	session: Pick<SwapSession, 'role'> &
		Partial<Pick<SwapSession, 'state' | 'retry_at' | 'token' | 'token_missed'>>
): string {
	if (session.role === 'host') {
		return session.token
			? 'The connection was lost. Send this new token to the other person to replace the old one.'
			: "The connection was lost. If the other person can't reconnect, a new token to send appears here.";
	}
	if (gaveUp(session) && session.token_missed) {
		return "That token didn't work. Ask for the token on the other person's screen, then paste it here.";
	}
	if (gaveUp(session)) {
		return "The connection was lost, and Sift is trying to reconnect. To reconnect sooner, ask for the token on the other person's screen, then paste it here.";
	}
	return 'The connection was lost. Sift keeps trying to reconnect, and asks you for a new token if this takes more than a few minutes.';
}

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

const bothSides = (words: string) => ({ host: words, guest: words });

const ENDED_BEFORE: Record<string, { host: string; guest: string }> = {
	older: bothSides(
		"The other person's version of Sift can't exchange files. Ask them to update Sift, or start a Swap that only sends."
	),
	'theirs older': bothSides(
		"The other person's version of Sift is too old. Ask them to update Sift, then swap again."
	),
	'mine older': bothSides('Your version of Sift is too old. Update Sift, then swap again.'),
	'not taken': {
		host: "The other person's Sift didn't accept that token.",
		guest:
			"The other person's Sift didn't accept that token. It may be from a Swap that ended, so ask for a new one."
	},
	'not reached': bothSides(
		"Sift couldn't connect to the other person's Sift. Join again with the token on the other person's screen."
	),
	'tunnel down': bothSides(
		"Your tunnel couldn't connect. Check it in Settings > Sites and Tunnels, then join again."
	),
	'other guest': {
		host: 'A different device tried to join this Swap, so Sift blocked it. Swap again to get a new token.',
		guest: "The other person's Sift didn't accept that token."
	},
	'device key': bothSides("Sift couldn't open the key for your device ID. Try again."),
	tried: {
		host: 'There were too many attempts to use this token. Start a new Swap.',
		guest:
			'There were too many attempts to use this token. Ask the other person to start a new Swap.'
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
				? "The Swap is done. There wasn't anything to send."
				: `The Swap is finished: ${files} ${verb}.`;
		case 'ended by you':
			return `You ended the Swap. ${files} ${verb}.`;
		case 'ended by them':
			return `The other person ended the Swap. ${files} ${verb}.`;
		case 'lost':
			return `The connection was lost. ${files} ${verb}.`;
		case 'refused':
			return "The codes didn't match, so Sift didn't send anything.";
		case 'wrong device':
			return "A different device used the token, so Sift didn't send anything.";
		case 'expired':
			return 'The token expired before anyone joined. Start a new Swap to get another one.';
		case 'used':
			return 'That token was already used. Ask the other person to start a new Swap.';
		case 'disk full':
			return 'This device ran out of disk space, so the Swap stopped. Free up disk space, then swap again.';
		default:
			return session.end_reason ? `The Swap ended: ${session.end_reason}.` : 'The Swap ended.';
	}
}

export function sentWords(sent: number, added: number | null | undefined, wanted: number): string {
	const said = `${sent.toLocaleString()} of ${wanted.toLocaleString()} files sent`;
	return added === null || added === undefined
		? said
		: `${said}, ${added.toLocaleString()} added to the other person's library`;
}

export function addingWords(
	session: Pick<SwapSession, 'sent_files' | 'wanted_files'> & { finished?: boolean }
): string | null {
	const sentAll = session.wanted_files > 0 && session.sent_files >= session.wanted_files;
	return sentAll && !session.finished
		? "Waiting for the other person's Sift to add what you sent"
		: null;
}

export function endingWords(session: Pick<SwapSession, 'role' | 'two_way' | 'only'>): string {
	if (isExchange(session)) {
		return 'Both of you are adding the files you received before the exchange ends.';
	}
	const sends = session.only ? session.only === 'send' : session.role === 'host';
	return sends
		? "Waiting for the other person's Sift to add what you sent before the Swap ends."
		: 'Adding the files you received to your library before the Swap ends.';
}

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

export function landingWords(
	folder: string,
	shortId?: string,
	noun: 'Swap' | 'exchange' = 'Swap'
): string {
	const parent = shortId ? `Swap-${shortId}` : `a new folder for this ${noun}`;
	return `Sift saves the files you receive in ${parent}, in ${folder}, with a subfolder for each Person or Site.`;
}

export type LeftOut = components['schemas']['LeftOut'];

export function leftOutWords(
	named: readonly LeftOut[],
	other: number,
	one: KeptOutFile | null = null
): ToastWords[] {
	const lines: ToastWords[] = named.map((pick) => {
		const link = thing(pick.kind, pick.id, pick.name);
		if (pick.kind === 'asset') return [...leftOutPieces(link, { mark: pick.mark, by: [] }), '.'];
		const mark = pick.mark === 'local' ? 'has lookups turned off' : 'has swapping turned off';
		const files = `${filesSaid(pick.files)} ${pick.files === 1 ? "isn't" : "aren't"} included.`;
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
			`${lead} aren't included, because lookups or swapping are turned off for them or something they belong to.`
		);
	}
	return lines;
}

export function tooLongWords(filters: SwapWeight['too_long'] | undefined): string[] {
	return (filters ?? []).map(({ name, past, most }) => {
		const cap = most.toLocaleString();
		if (past === 'value')
			return `A filter in the saved filter "${name}" has more than ${cap} characters. Shorten it to use this saved filter.`;
		return `The saved filter "${name}" has more than ${cap} filters. Remove some to use it.`;
	});
}

export function startBlocked(
	weight: Pick<SwapWeight, 'files'> | null,
	chosen: readonly Chosen[],
	both: boolean
): string | null {
	if (weight === null || weight.files > 0 || both) return null;
	if (chosen.some((one) => one.kind === 'facial_fingerprints')) return null;
	return "You can't send anything you selected.";
}

export function sendingWords(
	weight: Pick<SwapWeight, 'files' | 'bytes'>,
	chosen: readonly Chosen[],
	both: boolean
): string {
	if (weight.files > 0) return `You'll send ${filesAndSize(weight.files, weight.bytes)}.`;
	const blocked = startBlocked(weight, chosen, both);
	if (blocked) return blocked;
	if (chosen.some((one) => one.kind === 'facial_fingerprints')) {
		return "You'll send facial fingerprints without any files.";
	}
	return "You won't send any files, but you can still receive some.";
}

export type SwapRoom = components['schemas']['SwapRoom'];

export function roomWords(room: SwapRoom): string {
	const where = room.folder
		? `the disk the folder "${room.folder}" is on`
		: "the disk where Sift keeps received files until they're added to your library";
	const spare = room.spare ? `, ${size(room.spare)} always left free` : '';
	const figures = `${size(room.needed - (room.spare ?? 0)) ?? '0 B'} needed${spare}, ${size(room.free) ?? '0 B'} free`;
	return room.fits
		? `There's enough space on ${where}: ${figures}.`
		: `There isn't enough space on ${where} for these files: ${figures}. Select fewer files or free up disk space.`;
}

export function filesAndSize(files: number, bytes: number): string {
	const counted = files === 1 ? '1 file' : `${files.toLocaleString()} files`;
	const weight = size(bytes);
	return weight ? `${counted}, ${weight}` : counted;
}

export function inFours(id: string): string {
	const bare = id.replace(/[^A-Za-z0-9]/g, '').toUpperCase();
	return (bare.match(/.{1,4}/g) ?? []).join('-');
}
