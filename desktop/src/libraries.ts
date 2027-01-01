import { execFile } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';

import { INTERPRETER_ARGS } from './backend';
import { log } from './log';
import { bundlePaths, type DataLocations } from './paths';
import type { KnownLibrary } from './settings';

export const INSPECT_FLAG = '--inspect-library';
export const BACK_UP_FLAG = '--back-up-library';
export const ADOPT_FLAG = '--adopt-library';

export const DATABASE_FILENAME = 'sift.sqlite3';

export const SWITCH_NOTE = 'library-switch.json';

export const LIBRARIES_MARK = 'sift-libraries.json';
export const LIBRARIES_FOLDER = 'libraries';
export const LIBRARIES_HOME = 'sift-libraries-home.json';
export const OPENS_AT_START = 'opens_at_start';

export function librariesFolderOf(dataDir: string): string {
	const above = path.dirname(path.dirname(dataDir));
	if (fs.existsSync(path.join(above, LIBRARIES_MARK))) return above;
	return homeNamedBeside(dataDir) ?? path.join(path.dirname(dataDir), LIBRARIES_FOLDER);
}

function homeNamedBeside(dataDir: string): string | null {
	let written: unknown;
	try {
		written = JSON.parse(fs.readFileSync(path.join(path.dirname(dataDir), LIBRARIES_HOME), 'utf8'));
	} catch {
		return null;
	}
	const named =
		typeof written === 'object' && written !== null
			? (written as Record<string, unknown>).libraries
			: null;
	if (typeof named !== 'string' || !path.isAbsolute(named)) return null;
	return fs.existsSync(path.join(named, LIBRARIES_MARK)) ? named : null;
}

export function holdsLibrary(dataDir: string): boolean {
	return fs.existsSync(path.join(dataDir, DATABASE_FILENAME));
}

export function openingAtStart(dataDir: string): DataLocations | null {
	let written: unknown;
	try {
		written = JSON.parse(
			fs.readFileSync(path.join(librariesFolderOf(dataDir), LIBRARIES_MARK), 'utf8')
		);
	} catch {
		return null;
	}
	if (typeof written !== 'object' || written === null) return null;
	const chosen = (written as Record<string, unknown>)[OPENS_AT_START];
	if (typeof chosen !== 'object' || chosen === null) return null;
	const { data_dir: target, cache_dir: cache } = chosen as Record<string, unknown>;
	if (typeof target !== 'string' || typeof cache !== 'string') return null;
	if (!path.isAbsolute(target) || !path.isAbsolute(cache)) return null;
	if (!holdsLibrary(target)) return null;
	return { dataDir: target, cacheDir: cache };
}

const ASK_TIMEOUT_MS = 60_000;

export type Verdict = 'empty' | 'current' | 'older' | 'newer' | 'unreadable' | 'unknown';

export interface LibraryReport {
	verdict: Verdict;
	detail: string;
}

export async function inspectLibrary(
	locations: DataLocations,
	run: Runner = runBackend
): Promise<LibraryReport> {
	return inspectPath(locations.dataDir, run);
}

export async function inspectDatabase(
	file: string,
	run: Runner = runBackend
): Promise<LibraryReport> {
	return inspectPath(file, run);
}

async function inspectPath(target: string, run: Runner): Promise<LibraryReport> {
	const answer = await run([INSPECT_FLAG, target]);
	if (answer === null) return { verdict: 'unknown', detail: '' };
	const verdict = answer.verdict;
	if (
		verdict !== 'empty' &&
		verdict !== 'current' &&
		verdict !== 'older' &&
		verdict !== 'newer' &&
		verdict !== 'unreadable'
	) {
		return { verdict: 'unknown', detail: '' };
	}
	return {
		verdict,
		detail: typeof answer.detail === 'string' ? answer.detail : ''
	};
}

export async function backUpLibrary(
	locations: DataLocations,
	run: Runner = runBackend
): Promise<string | null> {
	const answer = await run([BACK_UP_FLAG, locations.dataDir]);
	if (answer === null || answer.ok !== true || typeof answer.copy !== 'string') return null;
	return answer.copy;
}

export async function adoptDatabase(
	file: string,
	locations: DataLocations,
	run: Runner = runBackend
): Promise<string | null> {
	const answer = await run([ADOPT_FLAG, file, locations.dataDir]);
	if (answer === null || answer.ok !== true || typeof answer.database !== 'string') return null;
	return answer.database;
}

export function takeSwitchNote(dataDir: string): DataLocations | null {
	const note = path.join(dataDir, SWITCH_NOTE);
	let text: string;
	try {
		text = fs.readFileSync(note, 'utf8');
	} catch {
		return null;
	}
	try {
		fs.rmSync(note, { force: true });
	} catch {}
	let parsed: unknown;
	try {
		parsed = JSON.parse(text);
	} catch {
		log.warning('library.switch_note_unreadable', {});
		return null;
	}
	if (typeof parsed !== 'object' || parsed === null) return null;
	const { data_dir: target, cache_dir: cache } = parsed as Record<string, unknown>;
	if (typeof target !== 'string' || typeof cache !== 'string') return null;
	if (!path.isAbsolute(target) || !path.isAbsolute(cache)) return null;
	return { dataDir: target, cacheDir: cache };
}

export type Runner = (args: string[]) => Promise<Record<string, unknown> | null>;

async function runBackend(args: string[]): Promise<Record<string, unknown> | null> {
	const { python } = bundlePaths();
	return new Promise((resolve) => {
		execFile(
			python,
			[...INTERPRETER_ARGS, '-m', 'sift.main', ...args],
			{ timeout: ASK_TIMEOUT_MS, windowsHide: true },
			(error, stdout) => {
				if (error) {
					log.warning('library.ask_failed', {
						args: args[0],
						reason: error.message
					});
					resolve(null);
					return;
				}
				try {
					const parsed: unknown = JSON.parse(lastLine(stdout));
					resolve(
						typeof parsed === 'object' && parsed !== null
							? (parsed as Record<string, unknown>)
							: null
					);
				} catch {
					log.warning('library.ask_unreadable', { args: args[0] });
					resolve(null);
				}
			}
		);
	});
}

function lastLine(text: string): string {
	const lines = text
		.split('\n')
		.map((one) => one.trim())
		.filter((one) => one !== '');
	return lines[lines.length - 1] ?? '';
}

export function remembered(
	known: readonly KnownLibrary[],
	locations: DataLocations,
	when: number
): KnownLibrary[] {
	const existing = known.find((one) => sameFolder(one.dataDir, locations.dataDir));
	const entry: KnownLibrary = {
		dataDir: locations.dataDir,
		cacheDir: locations.cacheDir,
		name: existing?.name ?? nameFor(locations.dataDir),
		lastOpened: when
	};
	return [entry, ...known.filter((one) => !sameFolder(one.dataDir, locations.dataDir))];
}

export function forgotten(known: readonly KnownLibrary[], dataDir: string): KnownLibrary[] {
	return known.filter((one) => !sameFolder(one.dataDir, dataDir));
}

export function find(known: readonly KnownLibrary[], dataDir: string): KnownLibrary | null {
	return known.find((one) => sameFolder(one.dataDir, dataDir)) ?? null;
}

export function sameFolder(a: string, b: string): boolean {
	return normalise(a) === normalise(b);
}

function normalise(folder: string): string {
	return path
		.normalize(folder)
		.replace(/[\\/]+$/, '')
		.toLowerCase();
}

export function nameFor(dataDir: string): string {
	const holding = path.dirname(path.normalize(dataDir));
	const named = path.basename(holding);
	return named === '' ? holding : named;
}

export function locationsUnder(root: string): DataLocations {
	return {
		dataDir: path.join(root, 'data'),
		cacheDir: path.join(root, 'cache')
	};
}

export type DatabasePlan =
	| { kind: 'library'; locations: DataLocations }
	| {
			kind: 'adopt';
			source: string;
			stem: string;
			root: string;
			locations: DataLocations;
	  }
	| { kind: 'refused'; refusal: string };

export function planForDatabase(file: string, known: readonly KnownLibrary[]): DatabasePlan {
	const name = path.basename(file);
	if (path.extname(name).toLowerCase() !== '.sqlite3') {
		return {
			kind: 'refused',
			refusal: 'Choose a Sift database. Its filename ends in .sqlite3.'
		};
	}
	if (name.toLowerCase() === DATABASE_FILENAME) {
		const dataDir = path.dirname(file);
		const cacheDir = find(known, dataDir)?.cacheDir ?? cacheBeside(dataDir);
		return { kind: 'library', locations: { dataDir, cacheDir } };
	}
	const stem = path.basename(name, path.extname(name));
	const root = path.join(path.dirname(file), stem);
	return {
		kind: 'adopt',
		source: file,
		stem,
		root,
		locations: locationsUnder(root)
	};
}

function cacheBeside(dataDir: string): string {
	const leaf = path.basename(dataDir);
	const holding = path.dirname(dataDir);
	if (leaf.toLowerCase() === 'data') return path.join(holding, 'cache');
	return path.join(holding, `${leaf}-cache`);
}

export function unmakeEmpty(root: string, locations: DataLocations): void {
	for (const folder of [locations.dataDir, locations.cacheDir, root]) {
		try {
			fs.rmdirSync(folder);
		} catch {}
	}
}
