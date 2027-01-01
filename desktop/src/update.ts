import { app, net, shell } from 'electron';
import { createHash, verify as verifySignature, createPublicKey } from 'node:crypto';
import * as fs from 'node:fs';
import * as path from 'node:path';

import { startSilently } from './silent-install';
import { closed } from './transfer';

export const PUBLIC_KEY_BASE64 = 'RWQm+3AM2DtyzCk6rdK/3lnoHwbSpaaIvkUnzyyx5eioE8OlcHsjM1RP';

export const SECOND_PUBLIC_KEY_BASE64: string | null = null;

export function trustedKeys(second: string | null = SECOND_PUBLIC_KEY_BASE64): readonly string[] {
	return second === null ? [PUBLIC_KEY_BASE64] : [PUBLIC_KEY_BASE64, second];
}

export const DEFAULT_FEED_URL = 'https://api.github.com/repos/nuvibes/sift/releases/latest';

export function feedAddress(chosen: string | null): string {
	return chosen !== null && chosen.trim() !== '' ? chosen.trim() : DEFAULT_FEED_URL;
}

const FEED_TIMEOUT_MS = 10_000;

const MAX_FEED_BYTES = 256 * 1024;

export type UpdateOutcome =
	| { ok: true; version: string }
	| {
			ok: false;
			reason: 'none' | 'unreachable' | 'incomplete' | 'unverified' | 'failed' | 'busy';
	  };

export interface Manifest {
	version: string;
	installer: string;
	sha256: string;
}

interface FeedAsset {
	name: string;
	browser_download_url: string;
}

interface Feed {
	tag_name?: string;
	assets?: FeedAsset[];
}

function publicKey(keyBase64: string): ReturnType<typeof createPublicKey> {
	const raw = Buffer.from(keyBase64, 'base64');
	const DER_PREFIX = Buffer.from('302a300506032b6570032100', 'hex');
	return createPublicKey({
		key: Buffer.concat([DER_PREFIX, raw.subarray(10)]),
		format: 'der',
		type: 'spki'
	});
}

export function signatureIsGood(
	content: Buffer,
	signature: string,
	keys: string | readonly string[] = trustedKeys()
): boolean {
	const lines = signature.split('\n').filter((line) => line.trim() !== '');
	const encoded = lines[1];
	if (encoded === undefined) return false;
	const raw = Buffer.from(encoded.trim(), 'base64');
	if (raw.length !== 74) return false;
	if (raw[0] !== 0x45 || raw[1] !== 0x64) return false;
	return (typeof keys === 'string' ? [keys] : keys).some((keyBase64) => {
		const keyId = Buffer.from(keyBase64, 'base64').subarray(2, 10);
		if (!raw.subarray(2, 10).equals(keyId)) return false;
		try {
			return verifySignature(null, content, publicKey(keyBase64), raw.subarray(10));
		} catch {
			return false;
		}
	});
}

const VERSION_SHAPE = /^(\d+)\.(\d+)\.(\d+)(?:-([0-9A-Za-z.-]+))?$/;

export function manifestFrom(body: string): Manifest | null {
	let parsed: unknown;
	try {
		parsed = JSON.parse(body);
	} catch {
		return null;
	}
	if (typeof parsed !== 'object' || parsed === null || Array.isArray(parsed)) return null;
	const { version, installer, sha256, ...rest } = parsed as Record<string, unknown>;
	if (Object.keys(rest).length > 0) return null;
	if (typeof version !== 'string' || !VERSION_SHAPE.test(version)) return null;
	if (typeof installer !== 'string' || !/^[\w.-]+\.exe$/.test(installer)) return null;
	if (typeof sha256 !== 'string' || !/^[0-9a-f]{64}$/.test(sha256)) return null;
	return { version, installer, sha256 };
}

export function compareVersions(a: string, b: string): number | null {
	const left = VERSION_SHAPE.exec(a.replace(/^v/, ''));
	const right = VERSION_SHAPE.exec(b.replace(/^v/, ''));
	if (left === null || right === null) return null;
	for (let i = 1; i <= 3; i += 1) {
		const difference = Number(left[i]) - Number(right[i]);
		if (difference !== 0) return difference;
	}
	const [pa, pb] = [left[4], right[4]];
	if (pa === pb) return 0;
	if (pa === undefined) return 1;
	if (pb === undefined) return -1;
	return pa < pb ? -1 : 1;
}

async function read(url: string, limit: number): Promise<Buffer | null> {
	try {
		const response = await net.fetch(url, {
			signal: AbortSignal.timeout(FEED_TIMEOUT_MS),
			headers: { accept: 'application/json, text/plain, */*' }
		});
		if (!response.ok) return null;
		const body = Buffer.from(await response.arrayBuffer());
		return body.byteLength > limit ? null : body;
	} catch {
		return null;
	}
}

async function download(url: string, target: string): Promise<boolean> {
	let opened: fs.WriteStream | null = null;
	try {
		const response = await net.fetch(url);
		if (!response.ok || response.body === null) return false;
		const out = fs.createWriteStream(target);
		opened = out;
		out.on('error', () => {});
		const reader = response.body.getReader();
		for (;;) {
			const { done, value } = await reader.read();
			if (done) break;
			if (value !== undefined) {
				await new Promise<void>((resolve, reject) =>
					out.write(value, (error) => (error ? reject(error) : resolve()))
				);
			}
		}
		await new Promise<void>((resolve) => out.end(resolve));
		return true;
	} catch {
		if (opened !== null) await closed(opened);
		fs.rmSync(target, { force: true });
		return false;
	}
}

function sha256Of(file: string): string {
	return createHash('sha256').update(fs.readFileSync(file)).digest('hex');
}

function stagingDirectory(): string {
	return path.join(app.getPath('temp'), 'sift-update');
}

export interface LaunchHooks {
	running?: string | null;
	beforeLaunch?: (version: string) => Promise<void>;
	afterLaunch?: () => void;
	silent?: boolean;
}

function leaveForTheInstaller(hooks: LaunchHooks): void {
	(hooks.afterLaunch ?? (() => app.quit()))();
}

async function stageInstaller(
	assets: FeedAsset[],
	manifest: Manifest
): Promise<string | UpdateOutcome> {
	const installer = assets.find((asset) => asset?.name === manifest.installer);
	if (installer === undefined || typeof installer.browser_download_url !== 'string') {
		return { ok: false, reason: 'incomplete' };
	}
	const expected = manifest.sha256;

	const staging = stagingDirectory();
	fs.rmSync(staging, { recursive: true, force: true });
	fs.mkdirSync(staging, { recursive: true });
	const target = path.join(staging, path.basename(installer.name).replace(/[^\w.-]+/g, '_'));

	if (!(await download(installer.browser_download_url, target))) {
		return { ok: false, reason: 'unreachable' };
	}
	if (sha256Of(target) !== expected) {
		fs.rmSync(target, { force: true });
		return { ok: false, reason: 'unverified' };
	}
	return target;
}

export async function applyUpdate(
	feedUrl: string = DEFAULT_FEED_URL,
	keyBase64: string | readonly string[] = trustedKeys(),
	hooks: LaunchHooks = {}
): Promise<UpdateOutcome> {
	const raw = await read(feedUrl, MAX_FEED_BYTES);
	if (raw === null) return { ok: false, reason: 'unreachable' };

	let feed: Feed;
	try {
		feed = JSON.parse(raw.toString('utf8')) as Feed;
	} catch {
		return { ok: false, reason: 'unreachable' };
	}

	const assets = Array.isArray(feed.assets) ? feed.assets : [];
	const named = (suffix: string) =>
		assets.find((asset) => typeof asset?.name === 'string' && asset.name.endsWith(suffix));
	const manifestAsset = named('.exe.manifest.json');
	const signature = named('.exe.manifest.json.minisig');
	if (manifestAsset === undefined || signature === undefined) {
		return { ok: false, reason: 'incomplete' };
	}

	const manifestBody = await read(manifestAsset.browser_download_url, 4096);
	const signatureBody = await read(signature.browser_download_url, 4096);
	if (manifestBody === null || signatureBody === null) return { ok: false, reason: 'unreachable' };

	if (!signatureIsGood(manifestBody, signatureBody.toString('utf8'), keyBase64)) {
		return { ok: false, reason: 'unverified' };
	}
	const manifest = manifestFrom(manifestBody.toString('utf8'));
	if (manifest === null) return { ok: false, reason: 'unverified' };
	if (typeof feed.tag_name !== 'string' || compareVersions(feed.tag_name, manifest.version) !== 0) {
		return { ok: false, reason: 'unverified' };
	}
	const running = hooks.running ?? null;
	const order = running === null ? null : compareVersions(manifest.version, running);
	if (order === null || order <= 0) return { ok: false, reason: 'none' };

	const target = await stageInstaller(assets, manifest);
	if (typeof target !== 'string') return target;

	await hooks.beforeLaunch?.(manifest.version);
	const failure =
		hooks.silent === true ? await startSilently(target) : await shell.openPath(target);
	if (failure !== '') return { ok: false, reason: 'failed' };
	leaveForTheInstaller(hooks);
	return { ok: true, version: manifest.version };
}
