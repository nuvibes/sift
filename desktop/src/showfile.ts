// SPDX-License-Identifier: AGPL-3.0-or-later

import { ipcMain, session, shell, type WebContents } from 'electron';

import { reachedHere } from './assets';
import { SHOW_FILE } from './channels';
import { log } from './log';
import { mayUseShare, shareOf, type ShareBook } from './shareask';
import { askingOrigin, isShareFromElsewhere, pressedHere, type ReachCheck } from './verbs';

export type ShowFileOutcome = 'shown' | 'elsewhere' | 'missing' | 'unavailable';

interface FileWhere {
	path: string | null;
	shared_path: string | null;
}

function isFileWhere(v: unknown): v is FileWhere {
	if (typeof v !== 'object' || v === null) return false;
	const o = v as Record<string, unknown>;
	return (
		(o.path === null || typeof o.path === 'string') &&
		(o.shared_path === null || typeof o.shared_path === 'string')
	);
}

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

async function reached(named: string | null): Promise<string | null> {
	if (named === null || named === '') return null;
	return reachedHere({ path: null, shared_path: named, filename: '', size_bytes: null });
}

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
		const frame = askingOrigin(event, reachOf, SHOW_FILE);
		if (frame === null || typeof assetId !== 'string' || assetId === '') return 'unavailable';
		if (!pressedHere(event, 'show_file')) return 'unavailable';
		const origin = frame.origin;
		const answered = await where(origin, assetId);
		if (answered === null || answered === 'missing') return answered ?? 'unavailable';

		const remote = reachOf(frame.url) === 'remote';
		const shared = answered.shared_path;
		const usable = shared !== null && isShareFromElsewhere(shared) ? shared : null;
		if (remote && usable === null) return 'elsewhere';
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
