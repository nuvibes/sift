import * as fs from 'node:fs';
import * as fsp from 'node:fs/promises';
import * as path from 'node:path';

import { isRemoteDrive, KEEP_IT_HERE, type DriveKindAsker } from './drives';
import type { DataLocations } from './paths';

const SIBLINGS = ['models', 'libraries'] as const;

export interface MoveProgress {
	copied: number;
	total: number;
}

export interface StorageReport extends DataLocations {
	dataBytes: number;
	cacheBytes: number;
	measuredAt: number | null;
	measuring: boolean;
}

export type MoveResult =
	| { ok: true; locations: DataLocations; renamed: boolean; left: string[] }
	| { ok: false; reason: string };

export interface Measured {
	bytes: number;
	unread: number;
}

export async function sizeOf(dir: string): Promise<Measured> {
	const total: Measured = { bytes: 0, unread: 0 };
	let entries: fs.Dirent[];
	try {
		entries = await fsp.readdir(dir, { withFileTypes: true });
	} catch {
		return { bytes: 0, unread: 1 };
	}
	for (const entry of entries) {
		const full = path.join(dir, entry.name);
		if (entry.isDirectory()) {
			const held = await sizeOf(full);
			total.bytes += held.bytes;
			total.unread += held.unread;
		} else if (entry.isFile()) {
			try {
				total.bytes += (await fsp.stat(full)).size;
			} catch {
				total.unread += 1;
			}
		}
	}
	return total;
}

const CROPS = [path.join('faces', 'detected'), path.join('faces', 'references')];
const SAMPLE = 256;
const LANES = 32;

async function sizesOf(files: string[]): Promise<number> {
	let total = 0;
	let next = 0;
	const lane = async (): Promise<void> => {
		while (next < files.length) {
			const file = files[next++] as string;
			try {
				const { size } = await fsp.stat(file);
				total += size;
			} catch {}
		}
	};
	await Promise.all(Array.from({ length: Math.min(LANES, files.length) }, lane));
	return total;
}

async function measured(dir: string, crops: ReadonlySet<string>, inCrops = false): Promise<number> {
	let entries: fs.Dirent[];
	try {
		entries = await fsp.readdir(dir, { withFileTypes: true });
	} catch {
		return 0;
	}
	const files = entries.filter((one) => one.isFile()).map((one) => path.join(dir, one.name));
	let total = 0;
	if (inCrops && files.length > SAMPLE) {
		files.sort();
		const step = files.length / SAMPLE;
		const sample = Array.from(
			{ length: SAMPLE },
			(_, at) => files[Math.floor(at * step)] as string
		);
		total = Math.round(((await sizesOf(sample)) / SAMPLE) * files.length);
	} else total = await sizesOf(files);
	for (const entry of entries.filter((one) => one.isDirectory())) {
		const inner = path.join(dir, entry.name);
		total += await measured(inner, crops, inCrops || crops.has(inner));
	}
	return total;
}

export async function measure(
	locations: DataLocations
): Promise<{ dataBytes: number; cacheBytes: number }> {
	const crops = new Set(CROPS.map((one) => path.join(locations.dataDir, one)));
	return {
		dataBytes: await measured(locations.dataDir, crops),
		cacheBytes: await measured(locations.cacheDir, crops)
	};
}

export async function describe(locations: DataLocations): Promise<StorageReport> {
	return { ...locations, ...(await measure(locations)), measuredAt: Date.now(), measuring: false };
}

export const SIZES_KEPT_MS = 10 * 60_000;

export class StorageSizes {
	private last: { key: string; dataBytes: number; cacheBytes: number; measuredAt: number } | null =
		null;
	private walk: Promise<void> | null = null;

	constructor(
		private readonly walkFolders: typeof measure = measure,
		private readonly now: () => number = Date.now
	) {}

	read(locations: DataLocations): StorageReport {
		const key = `${locations.dataDir}\n${locations.cacheDir}`;
		const known = this.last?.key === key ? this.last : null;
		const stale = known === null || this.now() - known.measuredAt >= SIZES_KEPT_MS;
		if (stale && this.walk === null) this.walk = this.measure(locations, key);
		return {
			...locations,
			dataBytes: known?.dataBytes ?? 0,
			cacheBytes: known?.cacheBytes ?? 0,
			measuredAt: known?.measuredAt ?? null,
			measuring: this.walk !== null
		};
	}

	settled(): Promise<void> {
		return this.walk ?? Promise.resolve();
	}

	private async measure(locations: DataLocations, key: string): Promise<void> {
		try {
			const sizes = await this.walkFolders(locations);
			this.last = { key, ...sizes, measuredAt: this.now() };
		} catch {
		} finally {
			this.walk = null;
		}
	}
}

export function isInside(outer: string, inner: string): boolean {
	const a = path.resolve(outer).toLowerCase();
	const b = path.resolve(inner).toLowerCase();
	return a === b || b.startsWith(a + path.sep);
}

export async function refuse(
	current: DataLocations,
	target: string,
	ask?: DriveKindAsker
): Promise<string | null> {
	if (!path.isAbsolute(target)) return "That isn't a full path to a folder.";
	if (await isRemoteDrive(target, ask)) return KEEP_IT_HERE;

	const holder = path.dirname(path.resolve(current.dataDir));
	if (path.resolve(target).toLowerCase() === holder.toLowerCase()) {
		return 'Sift already uses that folder.';
	}
	if (isInside(current.dataDir, target) || isInside(current.cacheDir, target)) {
		return 'That folder is inside the one Sift is using now. Choose another folder.';
	}

	let entries: string[];
	try {
		entries = await fsp.readdir(target);
	} catch (error) {
		const code = (error as NodeJS.ErrnoException).code;
		if (code === 'ENOENT') return "That folder doesn't exist.";
		if (code === 'ENOTDIR') return "That's a file, not a folder.";
		return "Sift couldn't open that folder.";
	}
	if (entries.length > 0) {
		return "That folder isn't empty. Choose an empty folder, or create a new one.";
	}

	try {
		const probe = path.join(target, '.sift-write-test');
		await fsp.writeFile(probe, '');
		await fsp.rm(probe);
	} catch {
		return "Sift doesn't have permission to save files in that folder.";
	}
	return null;
}

async function copyTree(from: string, to: string, seen: (bytes: number) => void): Promise<void> {
	await fsp.mkdir(to, { recursive: true });
	const entries: fs.Dirent[] = await fsp.readdir(from, { withFileTypes: true });
	for (const entry of entries) {
		const source = path.join(from, entry.name);
		const destination = path.join(to, entry.name);
		if (entry.isDirectory()) {
			await copyTree(source, destination, seen);
		} else if (entry.isFile()) {
			await fsp.copyFile(source, destination);
			seen((await fsp.stat(destination)).size);
		}
	}
}

interface Placed {
	from: string;
	to: string;
	copied: boolean;
}

async function linkIn(dir: string): Promise<string | null> {
	for (const entry of await fsp.readdir(dir, { withFileTypes: true })) {
		const full = path.join(dir, entry.name);
		const found = entry.isDirectory() ? await linkIn(full) : entry.isFile() ? null : full;
		if (found !== null) return found;
	}
	return null;
}

async function place(one: Placed, seen: (bytes: number) => void): Promise<void> {
	await fsp.mkdir(path.dirname(one.to), { recursive: true });
	try {
		await fsp.rename(one.from, one.to);
		one.copied = false;
		return;
	} catch (error) {
		if ((error as NodeJS.ErrnoException).code !== 'EXDEV') throw error;
	}
	const link = await linkIn(one.from);
	if (link !== null) {
		throw new Error(`${link} is a link to another location, and Sift can't copy a link`);
	}
	await copyTree(one.from, one.to, seen);
	const [copy, original] = [await sizeOf(one.to), await sizeOf(one.from)];
	if (copy.unread + original.unread > 0) {
		throw new Error("the copy couldn't be checked against the original");
	}
	if (copy.bytes < original.bytes) {
		throw new Error('the copy is smaller than the original');
	}
}

async function putBack(placed: readonly Placed[]): Promise<Placed[]> {
	const stuck: Placed[] = [];
	for (const one of [...placed].reverse()) {
		try {
			if (one.copied) await fsp.rm(one.to, { recursive: true, force: true });
			else await fsp.rename(one.to, one.from);
		} catch {
			if (!one.copied) stuck.push(one);
		}
	}
	return stuck;
}

export async function move(
	current: DataLocations,
	target: string,
	onProgress: (progress: MoveProgress) => void = () => {},
	keep: (locations: DataLocations) => void = () => {}
): Promise<MoveResult> {
	const reason = await refuse(current, target);
	if (reason !== null) return { ok: false, reason };

	const wanted: DataLocations = {
		dataDir: path.join(target, 'data'),
		cacheDir: path.join(target, 'cache')
	};
	const holder = path.dirname(current.dataDir);
	const moving: [string, string][] = [
		[current.cacheDir, wanted.cacheDir],
		...SIBLINGS.filter((name) => fs.existsSync(path.join(holder, name))).map(
			(name): [string, string] => [path.join(holder, name), path.join(target, name)]
		),
		[current.dataDir, wanted.dataDir]
	];
	let total = 0;
	for (const [from] of moving) total += (await sizeOf(from)).bytes;
	let copied = 0;
	const seen = (bytes: number) => {
		copied += bytes;
		onProgress({ copied, total });
	};

	onProgress({ copied: 0, total });
	const placed: Placed[] = [];
	try {
		for (const [from, to] of moving) {
			const one = { from, to, copied: true };
			placed.push(one);
			await place(one, seen);
		}
		keep(wanted);
	} catch (error) {
		const stuck = await putBack(placed);
		const after =
			stuck.length === 0
				? "You didn't lose anything. Sift is still using the previous folder."
				: `You didn't lose anything, but ${stuck.map((one) => one.to).join(' and ')} couldn't be moved back to ${holder}. Close Sift, then move ${stuck.length === 1 ? 'it' : 'them'} there yourself.`;
		return {
			ok: false,
			reason: `Sift couldn't move its data: ${(error as Error).message}. ${after}`
		};
	}
	const left: string[] = [];
	for (const one of placed.filter((each) => each.copied)) {
		await fsp.rm(one.from, { recursive: true, force: true }).catch(() => left.push(one.from));
	}
	return { ok: true, locations: wanted, renamed: placed.every((one) => !one.copied), left };
}
