import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';
import { WATERMARKS_READ_ON_IMPORT_KEY } from '$lib/library/watermarks.svelte';

export const GENERATE_KEY = 'importing.generate';
export const IDENTIFY_KEY = 'importing.identify';

const SCAN_KEY = 'importing.scan';

export const SCAN_KEYS = [
	'photo_sets.from_archives',
	'suggestions.scan',
	'suggestions.file_from_filenames',
	'suggestions.read_metadata',
	'dedup.scan'
] as const;

const MUSIC_FINGERPRINT_KEY = 'music.fingerprint';

export const GENERATE_KEYS = [
	'performance.generate_previews',
	'performance.generate_sprites',
	'performance.generate_fingerprints',
	MUSIC_FINGERPRINT_KEY,
	'performance.repair_playback'
] as const;

export const IDENTIFY_KEYS = [
	'performance.scan_faces_on_import',
	'semantic.describe_on_import',
	WATERMARKS_READ_ON_IMPORT_KEY
] as const;

export const GENERATE_PRODUCTS = ['thumbnails', 'previews', 'sprites', 'fingerprints'] as const;
export const IDENTIFY_PRODUCTS = ['faces', 'meaning', 'watermarks'] as const;

export type FolderList = components['schemas']['FolderList'];
export type FolderAnswers = components['schemas']['FolderAnswers'];
export type BuildSheet = components['schemas']['BuildSheet'];
export type BuildRow = components['schemas']['BuildRow'];
export type BuildStarted = components['schemas']['BuildStarted'];

export function fetchFolderAnswers(): Promise<FolderList> {
	return api.get<FolderList>('/importing/folders');
}

export function setFolderAnswers(
	rootId: string,
	answers: Record<string, boolean | null>
): Promise<FolderAnswers> {
	return api.put<FolderAnswers>(`/importing/folders/${rootId}`, { body: { answers } });
}

export function fetchBuildSheet(): Promise<BuildSheet> {
	return api.get<BuildSheet>('/importing/build');
}

export async function foldersOutOfReach(): Promise<{ id: string; name: string }[]> {
	const listed = await api.get<components['schemas']['RootsView']>('/library/roots');
	return listed.roots
		.filter((root) => root.reachable === false)
		.map((root) => ({ id: root.id, name: root.name }));
}

export type RetryResult = components['schemas']['RetryResult'];

export function retryBuild(products: string[]): Promise<RetryResult> {
	return api.post<RetryResult>('/importing/build/retry', { body: { products } });
}

export function startBuild(products: string[], tonight: boolean): Promise<BuildStarted> {
	return api.post<BuildStarted>('/importing/build', { body: { products, tonight } });
}
