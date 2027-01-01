// SPDX-License-Identifier: AGPL-3.0-or-later

import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { thing, type ToastPiece } from '$lib/components/common/toast-pieces';
import { counted, filesSaid } from '$lib/entity/entity-counts';
import { size } from '$lib/library/facts';
import { sayDuration } from '$lib/shell/duration';
import { refusedWords } from './manifest';

export type SwapReceipt = components['schemas']['SwapReceipt'];
export type ReceiptGroup = components['schemas']['ReceiptGroup'];
export type ReceiptUndo = components['schemas']['ReceiptUndo'];
export type ReceiptSkipped = components['schemas']['ReceiptSkipped'];
export type ReceiptListed = components['schemas']['ReceiptListed'];
export type ReceiptThing = components['schemas']['ReceiptThing'];
type ReceiptWhich = ReceiptListed['which'];

export type ReceiptKind = ReceiptGroup['kind'];

export function readReceipt(sessionId: string): Promise<SwapReceipt> {
	return api.get<SwapReceipt>(`/swap/receipts/${encodeURIComponent(sessionId)}`);
}

const LISTED_PAGE = 100;

export async function readListed(
	sessionId: string,
	which: ReceiptWhich,
	offset: number
): Promise<{ files: ReceiptThing[]; listed: number; rest: string[] }> {
	const page = await api.get<components['schemas']['ReceiptThings']>(
		`/swap/receipts/${encodeURIComponent(sessionId)}/listed/${which}`,
		{ query: { offset, limit: LISTED_PAGE } }
	);
	const rest: string[] = [];
	if (page.withheld > 0) rest.push(`${counted(page.withheld)} more you can't be shown`);
	if (page.unlisted > 0) rest.push(`${counted(page.unlisted)} more the receipt kept no name for`);
	return { files: page.things, listed: page.total, rest };
}

export function undoSwap(sessionId: string): Promise<SwapReceipt> {
	return api.post<SwapReceipt>(`/swap/receipts/${encodeURIComponent(sessionId)}/undo`);
}

const UNNAMED: Record<ReceiptKind, string> = {
	person: 'A person',
	site: 'A Site',
	collection: 'A Collection',
	photo_set: 'A Photo Set',
	songs: 'Songs',
	loose: 'Other files'
};

export function groupName(group: Pick<ReceiptGroup, 'kind' | 'name'>): string {
	return group.name ?? UNNAMED[group.kind];
}

export function deviceWords(receipt: Pick<SwapReceipt, 'device' | 'device_name'>): string {
	const id = receipt.device ?? 'another device';
	return receipt.device_name && receipt.device
		? `${receipt.device_name} (${receipt.device})`
		: (receipt.device_name ?? id);
}

const WORTH_SAYING_S = 60;

export function contextWords(receipt: SwapReceipt): string {
	const verb = receipt.role === 'guest' ? 'received' : 'sent';
	const noun = receipt.files === 1 ? 'file' : 'files';
	const bytes = size(receipt.bytes);
	const length = receipt.moving ?? receipt.seconds;
	const said = length === null ? null : sayDuration(length);
	const took = said ? `, in ${said}` : '';
	return `${noun} ${verb}${bytes ? `, ${bytes}` : ''}${took}`;
}

export function addedWords(
	receipt: Pick<SwapReceipt, 'role' | 'files' | 'added' | 'device' | 'device_name'>
): string | null {
	const added = receipt.added;
	if (receipt.role !== 'host' || added === null || added === undefined) return null;
	if (added >= receipt.files) return null;
	return `${counted(added)} of the files were added to the library on ${deviceWords(receipt)} before the Swap ended.`;
}

export function waitWords(receipt: Pick<SwapReceipt, 'role' | 'waited'>): string | null {
	if (receipt.waited === null || receipt.waited < WORTH_SAYING_S) return null;
	const how = receipt.role === 'guest' ? 'Joined' : 'Started';
	return `${how} ${sayDuration(receipt.waited)} before the first file.`;
}

function averageWords(rate: number | null): string | null {
	const said = rate ? size(rate) : null;
	return said ? `average ${said}/s` : null;
}

export function backWords(receipt: SwapReceipt): string | null {
	if (!receipt.two_way) return null;
	const verb = receipt.role === 'guest' ? 'sent' : 'received';
	if (receipt.back_files === 0) return `Nothing ${verb} in the other direction.`;
	const parts = [`And ${filesSaid(receipt.back_files)} ${verb} in the other direction`];
	const bytes = size(receipt.back_bytes);
	if (bytes) parts.push(bytes);
	const average = averageWords(receipt.back_rate);
	if (average) parts.push(average);
	return `${parts.join(', ')}.`;
}

export function howWords(receipt: SwapReceipt): string {
	const whence = receipt.role === 'guest' ? 'From' : 'To';
	const parts = [
		`${whence} ${deviceWords(receipt)}${receipt.tunnel ? ` through ${receipt.tunnel}` : ''}`
	];
	const average = averageWords(receipt.rate);
	if (average) parts.push(average);
	const cut =
		receipt.cut_offs === 1
			? 'the connection dropped once'
			: receipt.cut_offs > 1
				? `the connection dropped ${receipt.cut_offs.toLocaleString()} times`
				: null;
	const cutFor =
		receipt.cut_seconds >= WORTH_SAYING_S ? ` (${sayDuration(receipt.cut_seconds)})` : '';
	if (cut) parts.push(`${cut}${cutFor}`);
	return parts.join(', ');
}

export function filedWords(group: ReceiptGroup): string {
	const said: string[] = [];
	if (group.way === 'sent') said.push('sent');
	else if (group.filed === 'created') said.push('created');
	else if (group.filed === 'added') said.push(`added to ${groupName(group)}`);
	if (group.faces > 0)
		said.push(`${group.faces.toLocaleString()} ${group.faces === 1 ? 'face' : 'faces'} added`);
	if (group.usernames > 0) {
		said.push(
			`${group.usernames.toLocaleString()} ${group.usernames === 1 ? 'username' : 'usernames'} added`
		);
	}
	return said.join(', ');
}

const NAMELESS: Record<ReceiptThing['kind'], string> = {
	received: 'a file',
	asset: 'a file',
	person: 'a Person',
	site: 'a Site'
};

export function thingPiece(one: ReceiptThing): ToastPiece {
	if (!one.name) return { text: NAMELESS[one.kind] };
	return one.id ? thing(one.kind, one.id, one.name) : { text: one.name };
}

function opening(one: ReceiptThing): ToastPiece {
	const said = thingPiece(one);
	return one.name ? said : { text: said.text[0].toUpperCase() + said.text.slice(1) };
}

export function listedOf(receipt: SwapReceipt, which: ReceiptWhich): ReceiptListed | null {
	return receipt.listed?.find((one) => one.which === which) ?? null;
}

export interface ReceiptLine {
	pieces: ToastPiece[];
	opens: ReceiptListed[];
}

function openedBy(...found: (ReceiptListed | null)[]): ReceiptListed[] {
	return found.filter((one): one is ReceiptListed => !!one && one.count > 1 && one.opens);
}

export function refusedPieces(one: ReceiptThing): ToastPiece[] {
	const why = one.reason ? `: ${refusedWords(one.reason)}` : '';
	return [thingPiece(one), { text: why }];
}

export function notTakenWords(receipt: SwapReceipt): string[] {
	const said = receipt.skipped.map(
		(one) => `${groupName(one)} (${one.files.toLocaleString()}) skipped`
	);
	if (receipt.refused > 0) {
		const one = listedOf(receipt, 'refused')?.one?.name;
		said.push(`${one ?? receipt.refused.toLocaleString()} couldn't be imported`);
	}
	if (receipt.held > 0) said.push(`${receipt.held.toLocaleString()} already in library`);
	if (receipt.not_kept > 0) {
		said.push(
			`${filesSaid(receipt.not_kept)} received but not added, because the Swap ended first`
		);
	}
	return said;
}

function landedHere(receipt: SwapReceipt): number {
	return receipt.role === 'guest' ? receipt.files : receipt.back_files;
}

export function undoingWords(receipt: SwapReceipt): string {
	return `Undoing this ${receipt.two_way ? 'exchange' : 'Swap'}. You can follow the Undo in Activity.`;
}

export function undoneWords(undo: ReceiptUndo): string {
	const disk = undo.from_disk ? ' and deleted from disk' : ', and the files stay on disk';
	return `Undone: ${filesSaid(undo.files)} removed from the library${disk}.`;
}

export function inUseLine(receipt: SwapReceipt, undo: ReceiptUndo): ReceiptLine | null {
	if (undo.in_use === 0) return null;
	const held = listedOf(receipt, 'in_use');
	const pieces = held?.one
		? [opening(held.one), { text: ' is still in use. Undo again later to remove the file.' }]
		: [
				{
					text:
						undo.in_use === 1
							? '1 file is still in use. Undo again later to remove the file.'
							: `${counted(undo.in_use)} files are still in use. Undo again later to remove the files.`
				}
			];
	return { pieces, opens: openedBy(held) };
}

const KEPT: readonly [which: ReceiptWhich, one: string, several?: string][] = [
	['kept', ', already in your library before the Swap.'],
	['moved', ', moved after the Swap.'],
	[
		'stuck',
		", because Sift couldn't delete the file.",
		", because Sift couldn't delete the files."
	],
	['changed', ', changed after the Swap.']
];

function keptLine(listed: ReceiptListed, one: string, several: string): ReceiptLine {
	return {
		pieces: listed.one
			? [opening(listed.one), { text: ` was kept${one}` }]
			: [{ text: `${counted(listed.count)} kept${several}` }],
		opens: openedBy(listed)
	};
}

function madePiece(
	listed: ReceiptListed | null,
	count: number,
	one: string,
	several: string
): ToastPiece[] {
	if (listed?.one) return [thingPiece(listed.one)];
	return count > 0 ? [{ text: `${counted(count)} ${count === 1 ? one : several}` }] : [];
}

function madeLines(receipt: SwapReceipt, undo: ReceiptUndo): ReceiptLine[] {
	const [people, sites] = [listedOf(receipt, 'people'), listedOf(receipt, 'sites')];
	const made = [
		{ said: madePiece(people, undo.people, 'Person', 'People'), opens: openedBy(people) },
		{ said: madePiece(sites, undo.sites, 'Site', 'Sites'), opens: openedBy(sites) }
	].filter((one) => one.said.length > 0);
	const apart = made.length > 1 && made.every((one) => one.opens.length > 0);
	return (apart ? made.map((one) => [one]) : made.length > 0 ? [made] : []).map((line) => ({
		pieces: [
			{ text: 'The undo also deleted ' },
			...line.flatMap((one, at) => (at ? [{ text: ' and ' }, ...one.said] : one.said)),
			{ text: people?.one || sites?.one ? ', created by the Swap.' : ' that the Swap created.' }
		],
		opens: line.flatMap((one) => one.opens)
	}));
}

export function undoneMore(receipt: SwapReceipt, undo: ReceiptUndo): ReceiptLine[] {
	const lines: ReceiptLine[] = [];
	const known = (['kept', 'moved', 'stuck', 'gone'] as const).some((one) => listedOf(receipt, one));
	for (const [which, one, several = one] of KEPT) {
		const bare =
			which === 'kept' ? (known ? 0 : undo.kept) : which === 'changed' ? undo.changed : 0;
		const listed =
			listedOf(receipt, which) ??
			(bare > 0 ? { which, count: bare, opens: false, one: null } : null);
		if (listed) lines.push(keptLine(listed, one, several));
	}
	const gone = listedOf(receipt, 'gone')?.count ?? 0;
	if (gone > 0) {
		lines.push({
			pieces: [
				{
					text: `${filesSaid(gone)} ${gone === 1 ? 'was' : 'were'} already gone from your library.`
				}
			],
			opens: []
		});
	}
	return [...lines, ...madeLines(receipt, undo)];
}

export function undoQuestion(receipt: SwapReceipt): { title: string; consequence: string } {
	const noun = receipt.two_way ? 'exchange' : 'Swap';
	const count = receipt.undo?.in_use || landedHere(receipt);
	const one = count === 1;
	const disk = receipt.folder?.own
		? `${one ? 'The file is' : 'The files are'} deleted from disk in ${receipt.folder.path}`
		: `${one ? 'The file stays' : 'The files stay'} on disk, outside the ${noun}'s own folder`;
	return {
		title: `Undo this ${noun}?`,
		consequence: `${filesSaid(count)} ${one ? 'is' : 'are'} removed from your library, along with People and Sites that only the ${noun} created. ${disk}, and you can't reverse this.`
	};
}

function capital(words: string): string {
	return words === 'another device' ? 'Another device' : words;
}

export function headlineWords(
	receipt: Pick<SwapReceipt, 'reason' | 'two_way' | 'device' | 'device_name'>
): string {
	const noun = receipt.two_way ? 'exchange' : 'Swap';
	const other = capital(deviceWords(receipt));
	switch (receipt.reason) {
		case 'done':
			return 'Done';
		case 'ended by you':
			return `You ended the ${noun}`;
		case 'ended by them':
			return `${other} ended the ${noun}`;
		case 'lost':
			return `The connection to ${deviceWords(receipt)} was lost`;
		case 'disk full':
			return 'This device ran out of disk space';
		case 'not taken':
			return `${other} didn't accept the token`;
		case 'not reached':
			return `Sift couldn't connect to ${deviceWords(receipt)}`;
		case 'tunnel down':
			return "Your tunnel couldn't connect";
		case 'device key':
			return "Sift couldn't open the key for your device ID";
		default:
			return `The ${noun} ended`;
	}
}
