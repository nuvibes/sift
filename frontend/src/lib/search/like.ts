import type { components } from '$lib/api/schema';

export const LIKE_FIELD = 'like';

export function likeWall(assetId: string): string {
	return `/browse?${new URLSearchParams({ [LIKE_FIELD]: assetId })}`;
}

export function fileNameOf(
	file: Pick<components['schemas']['AssetDetail'], 'title' | 'filename' | 'original_filename'>
): string | null {
	return file.title || file.filename || file.original_filename || null;
}
