// SPDX-License-Identifier: AGPL-3.0-or-later
import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export type LedgerEvent = components['schemas']['LedgerEventView'];

export type LedgerPage = components['schemas']['LedgerPage'];

export const PAGE = 50;

interface LedgerAsk {
	limit?: number;
	offset?: number;
	kind?: string;
	verb?: string;
	decisions?: boolean;
}

export async function readLedger(ask: LedgerAsk = {}): Promise<LedgerPage> {
	return await api.get<LedgerPage>('/ledger', {
		query: {
			limit: ask.limit ?? PAGE,
			offset: ask.offset ?? 0,
			kind: ask.kind || undefined,
			verb: ask.verb || undefined,
			decisions: ask.decisions || undefined
		}
	});
}

type UndoneAll = components['schemas']['UndoneFoldView'];

export async function undoAll(
	eventId: string,
	narrowing: { kind?: string; verb?: string; decisions?: boolean } = {}
): Promise<UndoneAll> {
	return await api.post<UndoneAll>(`/ledger/${encodeURIComponent(eventId)}/undo-all`, {
		query: {
			kind: narrowing.kind || undefined,
			verb: narrowing.verb || undefined,
			decisions: narrowing.decisions || undefined
		}
	});
}

export const KINDS: Record<string, { many: string }> = {
	asset: { many: 'Files' },
	person: { many: 'People' },
	folder: { many: 'Folders' },
	pile: { many: 'Groups of faces' },
	username: { many: 'Usernames' },
	login: { many: 'Users' },
	guest_group: { many: 'Groups of guests' },
	tag: { many: 'Tags' },
	site: { many: 'Sites' },
	collection: { many: 'Collections' },
	photo_set: { many: 'Photo Sets' },
	song: { many: 'Songs' },
	shoot: { many: 'Shoots' },
	box: { many: 'Stash-boxes' },
	grant: { many: 'Shares' },
	setting: { many: 'Settings' },
	download: { many: 'Downloads' },
	run: { many: 'Tasks' },
	swap: { many: 'Swaps' },
	backup: { many: 'Backups' },
	database_file: { many: 'Database files' },
	computer: { many: 'The computer running Sift' },
	saved_filter: { many: 'Saved filters' },
	recap: { many: 'Recaps' }
};

export const VERBS: Record<string, { label: string }> = {
	added: { label: 'Added' },
	removed: { label: 'Removed' },
	renamed: { label: 'Renamed' },
	named: { label: 'Named' },
	filed: { label: 'Filed' },
	moved: { label: 'Moved' },
	linked: { label: 'Linked' },
	unlinked: { label: 'Removed a link' },
	hidden: { label: 'Hidden' },
	revealed: { label: 'Unhidden' },
	shared: { label: 'Shared' },
	unshared: { label: 'Stopped sharing' },
	restricted: { label: 'Kept private from a guest' },
	unrestricted: { label: 'No longer kept private' },
	kept_local: { label: 'Stash-box lookups turned off' },
	allowed: { label: 'Stash-box lookups turned on' },
	kept_from_swaps: { label: 'Kept out of Swaps' },
	allowed_in_swaps: { label: 'Let into Swaps again' },
	merged: { label: 'Merged' },
	edited: { label: 'Edited' },
	enriched: { label: 'Filled in from a stash-box' },
	asked: { label: 'Asked a stash-box' },
	scanned: { label: 'Fingerprinted' },
	face_run: { label: 'Looked for faces' },
	produced: { label: 'Created from another file' },
	deleted: { label: 'Deleted' },
	forgot: { label: 'Deleted what Sift knew' },
	downloaded: { label: 'Downloaded' },
	download_failed: { label: "Couldn't download" },
	paused: { label: 'Paused' },
	resumed: { label: 'Resumed' },
	cookies_saved: { label: 'Cookies saved' },
	cookies_replaced: { label: 'Cookies replaced' },
	cookies_forgotten: { label: 'Cookies deleted' },
	canceled: { label: 'Canceled' },
	saved: { label: 'Saved to a device' },
	ran: { label: 'Ran a task' },
	pressed: { label: 'Ran a task on a file' },
	decided: { label: 'Decided in Organize' },
	song_named: { label: 'Named a Song' },
	swap_started: { label: 'Started or joined a Swap' },
	swap_ended: { label: 'Swap ended' },
	swap_waiting: { label: 'Swap waiting for a token' },
	swap_port: { label: 'Swap port kept or changed' },
	swap_undone: { label: 'Swap undone' },
	swap_asked: { label: 'Asked for a Swap' },
	swap_withdrawn: { label: 'Withdrew a request for a Swap' },
	swap_declined: { label: 'Declined a request for a Swap' },
	swap_put_back: { label: 'Undid the decline of a request for a Swap' },
	restored: { label: 'Restored from a backup' },
	adopted: { label: 'Created from a database file' },
	sharing_turned_on: { label: 'Network sharing turned on' },
	sharing_turned_off: { label: 'Network sharing turned off' },
	start_with_windows_on: { label: 'Set to start with Windows' },
	start_with_windows_off: { label: 'No longer starts with Windows' },
	firewall_opened: { label: 'Firewall port opened' },
	storage_moved: { label: 'Sift data moved' },
	update_started: { label: 'Update started' },
	library_opened: { label: 'Another library opened' },
	restarted: { label: 'Restarted' },
	signed_in_outside: { label: 'Signed in from outside' },
	recounted: { label: 'Re-counted' },
	wall_sent: { label: 'Sent a Theater wall' }
};

export const ANY = 'all';

export function kindChoices(): { value: string; label: string }[] {
	return [
		{ value: ANY, label: 'Every type' },
		...Object.entries(KINDS).map(([value, said]) => ({ value, label: said.many }))
	];
}

export function verbChoices(): { value: string; label: string }[] {
	return [
		{ value: ANY, label: 'Every action' },
		...Object.entries(VERBS).map(([value, act]) => ({ value, label: act.label }))
	];
}
