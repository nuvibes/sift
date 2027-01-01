import { api } from '$lib/api/client';
import type { components } from '$lib/api/schema';

export type SameMusic = components['schemas']['SameMusic'];

export type SameMusicFile = components['schemas']['SameMusicFile'];

export type MusicFrom = components['schemas']['MusicFrom'];

export const SAME_MUSIC_FIELD = 'same_music';

export function sameMusicOf(assetId: string): Promise<SameMusic> {
	return api.get<SameMusic>(`/assets/${encodeURIComponent(assetId)}/same-music`);
}

export function sameMusicWall(assetId: string): string {
	return `/browse?${new URLSearchParams({ [SAME_MUSIC_FIELD]: assetId })}`;
}
