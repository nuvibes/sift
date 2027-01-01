import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import type { MediaKind, Playable, SavedCell } from './cell.svelte';
import type { StoredShape } from './layouts';
import type { Handed, Plays } from './plays';

interface KeptFile {
	id: string;
	at: number;
	seed: number | null;
	loop?: string;
	plays?: Plays;
}

interface KeptRun {
	empty: boolean;
	list: Handed[] | null;
	kind?: MediaKind;
}

export interface KeptWall {
	preset: { layout: string; shape: StoredShape; cells: SavedCell[] };
	playing: (KeptFile | null)[];
	runs: KeptRun[];
	draws: boolean;
	focused: number;
	vaultOpen: boolean;
}

const PREFIX = 'sift.theater.kept.';

export function storeWall(account: string, kept: KeptWall | null): void {
	try {
		if (kept === null) {
			sessionStorage.removeItem(PREFIX + account);
			return;
		}
		const playing = kept.playing.map((one) =>
			one === null ? null : { id: one.id, at: one.at, seed: one.seed, loop: one.loop }
		);
		sessionStorage.setItem(
			PREFIX + account,
			JSON.stringify({
				preset: kept.preset,
				playing,
				runs: kept.runs,
				draws: kept.draws,
				focused: kept.focused
			})
		);
	} catch {}
}

export function takeStoredWall(account: string): KeptWall | null {
	let raw: string | null;
	try {
		raw = sessionStorage.getItem(PREFIX + account);
		sessionStorage.removeItem(PREFIX + account);
	} catch {
		return null;
	}
	if (!raw) return null;
	try {
		return readWall(JSON.parse(raw));
	} catch {
		return null;
	}
}

function readWall(value: unknown): KeptWall | null {
	if (typeof value !== 'object' || value === null) return null;
	const { preset, playing, runs, draws, focused } = value as Record<string, unknown>;
	if (typeof preset !== 'object' || preset === null || !Array.isArray(playing)) return null;
	const { layout, shape, cells } = preset as Record<string, unknown>;
	if (typeof layout !== 'string' || !Array.isArray(cells) || !cells.every(isCell)) return null;
	return {
		preset: { layout, shape: shape as StoredShape, cells },
		playing: playing.map(readFile),
		runs: Array.isArray(runs) ? runs.map(readRun) : [],
		draws: draws !== false,
		focused: typeof focused === 'number' ? focused : 0,
		vaultOpen: false
	};
}

function isCell(value: unknown): value is SavedCell {
	return (
		typeof value === 'object' && value !== null && typeof (value as SavedCell).source === 'string'
	);
}

function readRun(value: unknown): KeptRun {
	const { empty, list, kind } = (value ?? {}) as Record<string, unknown>;
	return {
		empty: empty === true,
		list: Array.isArray(list) ? list.filter(isHandedId) : null,
		...(kind === 'video_gif' ? { kind } : {})
	};
}

function isHandedId(value: unknown): value is Handed {
	const { kind, id } = (value ?? {}) as Record<string, unknown>;
	return (kind === 'file' || kind === 'loop') && typeof id === 'string' && id !== '';
}

function readFile(value: unknown): KeptFile | null {
	if (typeof value !== 'object' || value === null) return null;
	const { id, at, seed, loop } = value as Record<string, unknown>;
	if (typeof id !== 'string' || !id) return null;
	return {
		id,
		at: typeof at === 'number' && Number.isFinite(at) && at > 0 ? at : 0,
		seed: typeof seed === 'number' ? seed : null,
		...(typeof loop === 'string' && loop ? { loop } : {})
	};
}

export async function keptFile(asked: string): Promise<Playable | null> {
	let detail: components['schemas']['AssetDetail'];
	try {
		detail = await api.get<components['schemas']['AssetDetail']>(`/assets/${asked}`);
	} catch {
		return null;
	}
	if (!detail.media_type) return null;
	const { id, media_type, duration_ms, thumb, art, original_filename, width, height } = detail;
	const { favorite, rating, concealed } = detail;
	return {
		id,
		media_type,
		duration_ms,
		thumb,
		art,
		original_filename,
		width,
		height,
		favorite,
		rating,
		concealed
	};
}
