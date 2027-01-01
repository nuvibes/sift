import type { KnownLibrary } from '../../shared/bridge';

import * as fs from 'node:fs';
import * as path from 'node:path';

import { defaultDataLocations, settingsFile, type DataLocations } from './paths';
import { isPlace, type SavedPlace } from './popout-place';
import { isAllowedShare, type AllowedShare } from './shareask';

export type Mode = 'standalone' | 'client';

export interface SavedServer {
	label: string;
	origin: string;
}

export interface DesktopSettings {
	version: 1;
	mode: Mode | null;
	dataDir: string | null;
	cacheDir: string | null;
	servers: SavedServer[];
	lastServer: string | null;
	feedUrl: string | null;
	shareOnNetwork: boolean;
	browser: string | null;
	downloadDir: string | null;
	keepRunningWhenClosed: boolean;
	libraries: KnownLibrary[];
	signingOffFromSift: boolean;
	signingKeptOff: boolean;
	allowedShares: AllowedShare[];
	popoutPlaces: SavedPlace[];
}

export type { KnownLibrary };

export function fresh(): DesktopSettings {
	return {
		version: 1,
		mode: null,
		dataDir: null,
		cacheDir: null,
		servers: [],
		lastServer: null,
		feedUrl: null,
		shareOnNetwork: false,
		browser: null,
		downloadDir: null,
		keepRunningWhenClosed: true,
		libraries: [],
		signingOffFromSift: false,
		signingKeptOff: false,
		allowedShares: [],
		popoutPlaces: []
	};
}

export function mayShare(mode: Mode | null): boolean {
	return mode === 'standalone';
}

export function withoutMode(settings: DesktopSettings): DesktopSettings {
	return { ...settings, mode: null, lastServer: null, shareOnNetwork: false };
}

export function load(): DesktopSettings {
	try {
		const raw = fs.readFileSync(settingsFile(), 'utf8');
		const parsed = JSON.parse(raw) as Partial<DesktopSettings>;
		return {
			...fresh(),
			...parsed,
			servers: Array.isArray(parsed.servers) ? parsed.servers.filter(isServer) : [],
			shareOnNetwork: parsed.shareOnNetwork === true,
			browser: typeof parsed.browser === 'string' && parsed.browser !== '' ? parsed.browser : null,
			downloadDir:
				typeof parsed.downloadDir === 'string' && parsed.downloadDir !== ''
					? parsed.downloadDir
					: null,
			keepRunningWhenClosed: parsed.keepRunningWhenClosed !== false,
			libraries: Array.isArray(parsed.libraries) ? parsed.libraries.filter(isLibrary) : [],
			signingOffFromSift: parsed.signingOffFromSift === true,
			signingKeptOff: parsed.signingKeptOff === true,
			allowedShares: Array.isArray(parsed.allowedShares)
				? parsed.allowedShares.filter(isAllowedShare)
				: [],
			popoutPlaces: Array.isArray(parsed.popoutPlaces) ? parsed.popoutPlaces.filter(isPlace) : [],
			version: 1
		};
	} catch {
		return fresh();
	}
}

function isLibrary(v: unknown): v is KnownLibrary {
	if (typeof v !== 'object' || v === null) return false;
	const o = v as Record<string, unknown>;
	return (
		typeof o.dataDir === 'string' &&
		o.dataDir !== '' &&
		typeof o.cacheDir === 'string' &&
		o.cacheDir !== '' &&
		typeof o.name === 'string' &&
		typeof o.lastOpened === 'number'
	);
}

function isServer(v: unknown): v is SavedServer {
	if (typeof v !== 'object' || v === null) return false;
	const o = v as Record<string, unknown>;
	return typeof o.label === 'string' && typeof o.origin === 'string';
}

export function save(settings: DesktopSettings): void {
	const target = settingsFile();
	fs.mkdirSync(path.dirname(target), { recursive: true });
	const tmp = `${target}.tmp`;
	fs.writeFileSync(tmp, JSON.stringify(settings, null, 2), 'utf8');
	fs.renameSync(tmp, target);
}

export function locations(settings: DesktopSettings): DataLocations {
	const fallback = defaultDataLocations();
	return {
		dataDir: settings.dataDir ?? fallback.dataDir,
		cacheDir: settings.cacheDir ?? fallback.cacheDir
	};
}
