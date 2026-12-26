/*
 * Whole shapes a session, a direction and an Undo start from, for tests and the DESIGN GALLERY:
 * each specimen names only what it changes, so a field the server adds is filled here once.
 */

import type { ReceiptUndo, SwapReceipt } from './receipt';
import type { SwapAgain, SwapDirection, SwapSession } from './swap';

/** A guest's swap with its code on the screen, nothing offered and nothing moved yet. */
export const SESSION: SwapSession = {
	id: 'S1',
	short_id: 'S1',
	role: 'guest',
	state: 'connected',
	code: 'K7Q2ZP',
	token: null,
	sentence: null,
	token_expires: null,
	peer_device: 'ABCD-EFGH',
	peer_name: null,
	for_device: null,
	for_name: null,
	swapped_before: null,
	tunnel_name: null,
	two_way: false,
	only: null,
	answered: false,
	sending: null,
	receiving: null,
	offer: null,
	manifest: null,
	now: null,
	streams: null,
	offered_files: 0,
	wanted_files: 0,
	sent_files: 0,
	sent_bytes: 0,
	wanted_bytes: null,
	rate_bps: null,
	unwanted_files: 0,
	received_files: null,
	added_files: null,
	kept_files: 0,
	kept_bytes: 0,
	refused: [],
	refused_count: 0,
	moving_since: null,
	retry_at: null,
	token_missed: false,
	rejoin_until: null,
	started_at: 1,
	ended_at: null,
	end_reason: null,
	finished: false,
	ending: false
};

/** One way of an exchange, nothing wanted yet. */
export const DIRECTION: SwapDirection = {
	offered_files: 0,
	wanted_files: 0,
	files: 0,
	bytes: 0,
	wanted_bytes: null,
	rate_bps: null,
	moving: false,
	received_files: null,
	added_files: null,
	streams: null,
	done: false
};

/** Swap again with a device whose last swap left nothing to start from. */
export const AGAIN: SwapAgain = {
	device: 'D1',
	name: null,
	way: 'send',
	chosen: [],
	dest_folder_id: null,
	tunnel_id: null
};

/** An Undo that removed nothing and kept nothing. */
export const UNDO: ReceiptUndo = {
	at: 0,
	files: 0,
	from_disk: true,
	people: 0,
	sites: 0,
	in_use: 0,
	kept: 0,
	changed: 0
};

/** What a guest is left with when a swap is over: three groups landed, one skipped, Undo offered. */
export const GUEST_RECEIPT: SwapReceipt = {
	session_id: 'session-1',
	role: 'guest',
	two_way: false,
	added: null,
	device: 'DESK-2F9A',
	device_name: null,
	started_at: 1_790_000_000,
	ended_at: 1_790_001_260,
	seconds: 1260,
	reason: 'done',
	files: 1065,
	bytes: 29_500_000_000,
	back_files: 0,
	back_bytes: 0,
	rate: 23_600_000,
	back_rate: null,
	moving: null,
	back_moving: null,
	waited: null,
	tunnel: 'NY-711',
	cut_offs: 1,
	cut_seconds: 0,
	not_kept: 0,
	folder: { id: 'folder-9', path: 'Swaps/Swap-825HYGXC', own: true },
	groups: [
		{
			kind: 'site',
			id: 'site-1',
			name: 'Northlight',
			way: 'landed',
			files: 348,
			bytes: 9_000_000_000,
			filed: 'added',
			faces: 0,
			usernames: 6
		},
		{
			kind: 'person',
			id: 'person-1',
			name: 'Ava',
			way: 'landed',
			files: 409,
			bytes: 11_000_000_000,
			filed: 'added',
			faces: 0,
			usernames: 0
		},
		{
			kind: 'person',
			id: 'person-2',
			name: 'Bryn',
			way: 'landed',
			files: 308,
			bytes: 9_500_000_000,
			filed: 'created',
			faces: 9,
			usernames: 0
		}
	],
	skipped: [{ kind: 'collection', id: null, name: 'Summer edits', files: 51 }],
	refused: 1,
	held: 203,
	listed: [],
	undo: null,
	undoing: false,
	can_undo: true
};
