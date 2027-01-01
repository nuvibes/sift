import type { components } from '$lib/api/schema';
import { coverUrl } from '$lib/entity/art';
import { creatorArt } from '$lib/entity/creator-art.svelte';
import { faceCoverUrl } from '$lib/people/faces.svelte';
import { iconOf, pageOf, type EntityKind } from '$lib/entity/related.svelte';
import type { IconName } from '$lib/design/icons';
import type { ChipPicture } from '$lib/components/common/Chip.svelte';
import type { ChoicePicture, PickChoice } from '$lib/components/common/verbs';

export type CoverOf = Partial<
	Pick<
		components['schemas']['PersonView'],
		'cover_asset_id' | 'cover_upload_id' | 'cover_at_ms' | 'cover_frame' | 'art'
	>
> &
	Partial<Pick<components['schemas']['SiteView'], 'icon'>>;

type EntityPicture = ChipPicture & { src: string };

type LinkCover = CoverOf & { pictured?: boolean | null };

export function linkPicture(
	kind: EntityKind,
	id: string,
	name: string,
	link: LinkCover
): ChipPicture {
	if (link.pictured === false) {
		const glyph = glyphOf(kind);
		return { src: null, instead: null, name, ...(glyph ? { glyph } : {}) };
	}
	return entityPicture(kind, id, name, link.pictured ? link : undefined);
}

export function glyphOf(kind: EntityKind): IconName | undefined {
	return kind === 'song' ? iconOf('song') : undefined;
}

export function entityPicture(
	kind: EntityKind,
	id: string,
	name: string,
	cover?: CoverOf
): EntityPicture {
	const mark = null;
	const src = cover
		? coverUrl(pageOf(kind, id), cover.art ?? null, {
				uploadId: cover.cover_upload_id,
				assetId: cover.cover_asset_id,
				atMs: cover.cover_at_ms,
				frame: cover.cover_frame,
				icon: cover.icon
			})
		: coverUrl(pageOf(kind, id));
	const glyph = glyphOf(kind);
	return { src, instead: mark, name, ...(glyph ? { glyph } : {}) };
}

export type Drawable = {
	id: string;
	name: string;
	depth?: number;
	within?: string | null;
	parent_name?: string | null;
} & Partial<
	Pick<
		components['schemas']['PersonView'],
		'cover_asset_id' | 'cover_upload_id' | 'cover_at_ms' | 'cover_frame' | 'cover_track_id' | 'art'
	>
> &
	Partial<Pick<components['schemas']['SiteView'], 'icon'>>;

export function drawnBy(kind: EntityKind, row: Drawable): ChoicePicture | undefined {
	const page = pageOf(kind, row.id);
	const art = row.art ?? null;
	const frame = row.cover_frame ?? null;
	if (row.cover_upload_id) {
		return { src: coverUrl(page, art, { uploadId: row.cover_upload_id, frame }) };
	}
	if (row.cover_asset_id && row.cover_track_id) {
		return { src: faceCoverUrl(row.cover_track_id, art) };
	}
	if (row.cover_asset_id) {
		return {
			src: coverUrl(page, art, { assetId: row.cover_asset_id, atMs: row.cover_at_ms, frame }),
			instead: `/api/assets/${encodeURIComponent(row.cover_asset_id)}/thumb`
		};
	}
	if (kind === 'person' && creatorArt.has(row.name)) {
		return { src: `/api/creator-art/${encodeURIComponent(row.name)}` };
	}
	if (row.icon) return { src: coverUrl(page, art, { icon: row.icon }), mark: true };
	return undefined;
}

export function pickRow(kind: EntityKind, row: Drawable): PickChoice {
	const picture = drawnBy(kind, row);
	return {
		id: row.id,
		name: row.name,
		...(picture ? { picture } : {}),
		...(row.depth ? { depth: row.depth } : {}),
		...((row.within !== undefined ? row.within : row.parent_name)
			? { within: (row.within !== undefined ? row.within : row.parent_name) as string }
			: {})
	};
}

function linkMark(url: string): string | null {
	let host: string;
	try {
		host = new URL(url).hostname;
	} catch {
		return null;
	}
	if (!host.includes('.')) return null;
	return `/api/sites/icons/for?host=${encodeURIComponent(host.toLowerCase())}`;
}

export function linkMarks(url: string, siteName?: string | null): string[] {
	const found: string[] = [];
	const byHost = linkMark(url);
	if (byHost) found.push(byHost);
	return found;
}
