import { execFile } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';

import { librariesFolderOf } from './libraries';
import type { DataLocations } from './paths';

export const REGISTRY_KEY = 'HKCU\\Software\\Sift';

export const DATA_VALUE = 'LibraryData';
export const CACHE_VALUE = 'CacheData';
export const LIBRARIES_VALUE = 'LibrariesFolder';

export type Runner = (file: string, args: string[]) => void;

const run: Runner = (file, args) => {
	execFile(file, args, () => {});
};

export function recordForUninstaller(
	where: DataLocations | null,
	exec: Runner = run,
	librariesOf: (dataDir: string) => string = librariesFolderOf
): void {
	if (where === null) {
		exec('reg.exe', ['delete', REGISTRY_KEY, '/f']);
		return;
	}
	exec('reg.exe', [
		'add',
		REGISTRY_KEY,
		'/v',
		DATA_VALUE,
		'/t',
		'REG_SZ',
		'/d',
		where.dataDir,
		'/f'
	]);
	exec('reg.exe', [
		'add',
		REGISTRY_KEY,
		'/v',
		CACHE_VALUE,
		'/t',
		'REG_SZ',
		'/d',
		where.cacheDir,
		'/f'
	]);
	const libraries = librariesOf(where.dataDir);
	const device = path.win32.dirname(libraries);
	if (path.win32.parse(device).root === device) {
		exec('reg.exe', ['delete', REGISTRY_KEY, '/v', LIBRARIES_VALUE, '/f']);
		return;
	}
	exec('reg.exe', [
		'add',
		REGISTRY_KEY,
		'/v',
		LIBRARIES_VALUE,
		'/t',
		'REG_SZ',
		'/d',
		libraries,
		'/f'
	]);
}

export type Reader = (file: string, args: string[]) => Promise<string | null>;

const read: Reader = (file, args) =>
	new Promise((resolve) => {
		execFile(file, args, { windowsHide: true }, (error, stdout) => resolve(error ? null : stdout));
	});

function valueIn(printed: string | null, name: string): string | null {
	if (printed === null) return null;
	for (const line of printed.split(/\r?\n/)) {
		const found = new RegExp(`^\\s*${name}\\s+REG_SZ\\s+(.+?)\\s*$`).exec(line);
		if (found?.[1] !== undefined && found[1] !== '') return found[1];
	}
	return null;
}

export async function rememberedDataLocation(
	reader: Reader = read,
	exists: (file: string) => boolean = fs.existsSync
): Promise<DataLocations | null> {
	const dataDir = valueIn(
		await reader('reg.exe', ['query', REGISTRY_KEY, '/v', DATA_VALUE]),
		DATA_VALUE
	);
	const cacheDir = valueIn(
		await reader('reg.exe', ['query', REGISTRY_KEY, '/v', CACHE_VALUE]),
		CACHE_VALUE
	);
	if (dataDir === null || cacheDir === null) return null;
	if (!exists(path.join(dataDir, 'sift.sqlite3'))) return null;
	return { dataDir, cacheDir };
}
