import { dialog } from 'electron';
import * as fs from 'node:fs';
import * as path from 'node:path';

import { isRemoteDrive, KEEP_IT_HERE, type DriveKindAsker } from './drives';
import { DATABASE_FILENAME } from './libraries';
import { defaultDataLocations } from './paths';
import type { DataLocations } from './paths';
import type { DesktopSettings } from './settings';
import { rememberedDataLocation } from './uninstall';

export function suggestedDataLocation(): DataLocations {
	return defaultDataLocations();
}

export interface Offered {
	locations: DataLocations;
	existing: boolean;
}

export async function offeredDataLocation(
	remembered: () => Promise<DataLocations | null> = rememberedDataLocation,
	exists: (file: string) => boolean = fs.existsSync
): Promise<Offered> {
	const kept = await remembered();
	if (kept !== null) return { locations: kept, existing: true };
	const suggested = suggestedDataLocation();
	return {
		locations: suggested,
		existing: exists(path.join(suggested.dataDir, DATABASE_FILENAME))
	};
}

export async function pickDataLocation(): Promise<DataLocations | null> {
	const picked = await dialog.showOpenDialog({
		title: 'Choose where Sift keeps your library',
		properties: ['openDirectory', 'createDirectory', 'dontAddToRecent'],
		buttonLabel: 'Keep library here'
	});
	const chosen = picked.filePaths[0];
	if (picked.canceled || chosen === undefined) return null;
	return { dataDir: `${chosen}\\data`, cacheDir: `${chosen}\\cache` };
}

export function assertWritable(locations: DataLocations): string | null {
	for (const dir of [locations.dataDir, locations.cacheDir]) {
		try {
			fs.mkdirSync(dir, { recursive: true });
			fs.accessSync(dir, fs.constants.W_OK);
		} catch (err) {
			return `Sift can't save files in ${dir}.\n\n${err instanceof Error ? err.message : String(err)}`;
		}
	}
	return null;
}

export async function refuseLocation(
	locations: DataLocations,
	ask?: DriveKindAsker
): Promise<string | null> {
	if (await isRemoteDrive(locations.dataDir, ask)) return KEEP_IT_HERE;
	return assertWritable(locations);
}

export function needsFirstRun(settings: DesktopSettings): boolean {
	return settings.mode === null || (settings.mode === 'standalone' && settings.dataDir === null);
}

export function firstRunRoute(settings: DesktopSettings): string | null {
	if (settings.mode === null) return '/start';
	if (settings.mode === 'standalone' && settings.dataDir === null) return '/library-location';
	return null;
}
