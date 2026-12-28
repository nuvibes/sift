// SPDX-License-Identifier: AGPL-3.0-or-later
/* Open in Explorer: one file shown in its folder, selected. Never opened, never run. */

import { ipcMain, session, shell, type WebContents } from 'electron';

import { reachedHere } from './assets';
import { SHOW_FILE } from './channels';
import { log } from './log';
import { originOf } from './originof';
import { mayUseShare, shareOf, type ShareBook } from './shareask';
import { askingFrame, isShareFromElsewhere, pressedHere, type ReachCheck } from './verbs';

/** `elsewhere`: the file is on the other computer and no share of it reaches this one. `missing`:
 *  Sift knows the file but it is not where it was, or its drive is not connected. */
export type ShowFileOutcome = 'shown' | 'elsewhere' | 'missing' | 'unavailable';

/** Where the server says the file is: `/assets/{id}/where`. */
interface FileWhere {
	path: string | null;
	shared_path: string | null;
}

/* Checked, not cast: from a server on another computer this is untrusted input. */
function isFileWhere(v: unknown): v is FileWhere {
	if (typeof v !== 'object' || v === null) return false;
	const o = v as Record<string, unknown>;
	return (
		(o.path === null || typeof o.path === 'string') &&
		(o.shared_path === null || typeof o.shared_path === 'string')
	);
}

/** The answer, `missing` for a file the server has no place for, or null when it was not asked. */
async function where(origin: string, assetId: string): Promise<FileWhere | 'missing' | null> {
	const url = `${origin}/api/assets/${encodeURIComponent(assetId)}/where`;
	try {
		const response = await session.defaultSession.fetch(url);
		if (response.status === 404) return 'missing';
		if (!response.ok) return null;
		const answer: unknown = await response.json();
		return isFileWhere(answer) ? answer : null;
	} catch {
		return null;
	}
}

/** A file this machine can see, within the time a share is given (`reachedHere`). */
async function reached(named: string | null): Promise<string | null> {
	if (named === null || named === '') return null;
	return reachedHere({ path: null, shared_path: named, filename: '', size_bytes: null });
}

/** Whether somebody here has allowed, or now allows, the share this path is on. */
async function allowedHere(
	shares: ShareBook | null,
	contents: WebContents,
	origin: string,
	named: string | null
): Promise<boolean> {
	const share = named === null ? null : shareOf(named);
	if (shares === null || share === null) return false;
	return mayUseShare(shares, contents, origin, share);
}

export function registerShowFile(reachOf: ReachCheck, shares: ShareBook | null = null): void {
	ipcMain.handle(SHOW_FILE, async (event, assetId: unknown): Promise<ShowFileOutcome> => {
		const frame = askingFrame(event, reachOf, SHOW_FILE);
		if (frame === null || typeof assetId !== 'string' || assetId === '') return 'unavailable';
		if (!pressedHere(event, 'show_file')) return 'unavailable';
		const origin = originOf(frame.url);
		if (origin === null) return 'unavailable';
		const answered = await where(origin, assetId);
		if (answered === null || answered === 'missing') return answered ?? 'unavailable';

		/* A server elsewhere describes ITS disk: only a share of the home network is looked at. */
		const remote = reachOf(frame.url) === 'remote';
		const shared = answered.shared_path;
		const usable = shared !== null && isShareFromElsewhere(shared) ? shared : null;
		if (remote && usable === null) return 'elsewhere';
		/* A share a server elsewhere names is opened only once somebody here has said it may be. */
		if (remote && !(await allowedHere(shares, event.sender, origin, usable))) return 'elsewhere';
		const found = await reached(remote ? usable : (answered.path ?? usable));
		if (found === null) {
			log.info('show_file.not_found', { asset_id: assetId, remote });
			return remote ? 'elsewhere' : 'missing';
		}
		shell.showItemInFolder(found);
		return 'shown';
	});
}
