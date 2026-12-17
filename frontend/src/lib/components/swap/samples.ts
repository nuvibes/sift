/*
 * Whole shapes a session, a direction and an Undo start from, for tests and the DESIGN GALLERY:
 * each specimen names only what it changes, so a field the server adds is filled here once.
 */

import type { ReceiptUndo } from './receipt';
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
