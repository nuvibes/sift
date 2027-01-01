import { app, session } from 'electron';
import * as fs from 'node:fs';
import * as path from 'node:path';

import { ORIGIN as LOCAL_ORIGIN } from './backend';
import { log } from './log';
import type { Arriving, Progress } from './transfer';
import { transfers } from './transfers';
import { zoneFor } from './zone';

export type { Arriving, Progress };

export interface LocalFile {
	path: string | null;
	shared_path?: string | null;
	filename: string;
	size_bytes: number | null;
	holds_a_place?: boolean;
}

const SHARE_TIMEOUT_MS = 1500;

export async function reachedHere(file: LocalFile): Promise<string | null> {
	const shared = file.shared_path;
	if (typeof shared !== 'string' || shared === '') return null;
	const asked = fs.promises.stat(shared).catch(() => null);
	const timeout = new Promise<null>((settle) => setTimeout(() => settle(null), SHARE_TIMEOUT_MS));
	const found = await Promise.race([asked, timeout]);
	if (found === null || !found.isFile()) return null;
	if (file.size_bytes !== null && found.size !== file.size_bytes) return null;
	return shared;
}

const TEMP_DIRECTORY = 'sift-drag';

function tempRoot(): string {
	return path.join(app.getPath('temp'), TEMP_DIRECTORY);
}

export function clearFetchedFiles(): void {
	try {
		fs.rmSync(tempRoot(), { recursive: true, force: true });
	} catch (err) {
		log.warning('drag.copies_kept', { reason: (err as NodeJS.ErrnoException).code ?? String(err) });
	}
}

const UNSAFE_IN_NAME = /[^A-Za-z0-9._ -]+/g;

export function safeName(name: string): string {
	const cleaned = name.replace(UNSAFE_IN_NAME, '_').replace(/^\.+/, '').trim().slice(0, 120);
	return cleaned === '' ? 'file' : cleaned;
}

export async function localFile(origin: string, assetId: string): Promise<LocalFile | null> {
	const url = `${origin}/api/assets/${encodeURIComponent(assetId)}/local-file`;
	try {
		const response = await session.defaultSession.fetch(url);
		if (!response.ok) return null;
		const answer: unknown = await response.json();
		return isLocalFile(answer) ? answer : null;
	} catch {
		return null;
	}
}

function isLocalFile(v: unknown): v is LocalFile {
	if (typeof v !== 'object' || v === null) return false;
	const o = v as Record<string, unknown>;
	const shared = o.shared_path;
	return (
		(o.path === null || typeof o.path === 'string') &&
		(shared === undefined || shared === null || typeof shared === 'string') &&
		(o.holds_a_place === undefined || typeof o.holds_a_place === 'boolean') &&
		typeof o.filename === 'string' &&
		(o.size_bytes === null || typeof o.size_bytes === 'number')
	);
}

export function arrivingAt(assetId: string, file: LocalFile): Arriving {
	const directory = path.join(
		tempRoot(),
		file.holds_a_place === true ? `${safeName(assetId)}-unplaced` : safeName(assetId)
	);
	const finished = path.join(directory, safeName(file.filename));
	return { partial: `${finished}.partial`, finished };
}

export function alreadyFetched(assetId: string, file: LocalFile): string | null {
	const { finished } = arrivingAt(assetId, file);
	return fs.existsSync(finished) ? finished : null;
}

async function signedInHeaders(origin: string): Promise<Record<string, string>> {
	try {
		const held = await session.defaultSession.cookies.get({ url: origin });
		if (held.length === 0) return {};
		return { Cookie: held.map((one) => `${one.name}=${one.value}`).join('; ') };
	} catch {
		return {};
	}
}

export function outgoingUrl(origin: string, assetId: string, file: LocalFile): string {
	const id = encodeURIComponent(assetId);
	return file.holds_a_place === true
		? `${origin}/api/assets/${id}/outgoing`
		: `${origin}/api/assets/${id}/stream`;
}

export async function fetchToTemp(
	origin: string,
	assetId: string,
	file: LocalFile,
	onProgress: Progress
): Promise<string | null> {
	const at = arrivingAt(assetId, file);
	if (fs.existsSync(at.finished)) return at.finished;
	const url = outgoingUrl(origin, assetId, file);
	const headers = await signedInHeaders(origin);
	return transfers().start(
		url,
		headers,
		at,
		file.size_bytes,
		onProgress,
		zoneFor(url, LOCAL_ORIGIN)
	);
}
