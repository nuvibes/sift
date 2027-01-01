import { frameToken, type Frame } from '$lib/entity/cover-frame';
import type { components } from '$lib/api/schema';
import outlines from '$lib/generated/icon-outlines.json';

const HIDDEN_MARK = outlines.visibility_off;

type Summary = components['schemas']['AssetSummary'];

export type Pictured = Pick<Summary, 'id'> & Partial<Pick<Summary, 'art' | 'concealed'>>;

function addressed(path: string, art: string | null | undefined): string {
	return art ? `${path}?v=${encodeURIComponent(art)}` : path;
}

const FALLBACK_INK = 'graytext';

function hiddenMarkOf(ink: string): string {
	const svg =
		`<svg xmlns="http://www.w3.org/2000/svg" viewBox="${HIDDEN_MARK.view}">` +
		`<g transform="scale(1,-1)"><path fill="${ink}" d="${HIDDEN_MARK.path}"/></g></svg>`;
	return `data:image/svg+xml,${encodeURIComponent(svg)}`;
}

let drawn = { ink: '', url: '' };

export function hiddenMark(): string {
	const ink =
		typeof document === 'undefined'
			? FALLBACK_INK
			: getComputedStyle(document.documentElement).getPropertyValue('--sift-ink-3').trim() ||
				FALLBACK_INK;
	if (drawn.ink !== ink) drawn = { ink, url: hiddenMarkOf(ink) };
	return drawn.url;
}

export function thumbUrl(item: Pictured): string {
	if (item.concealed) return hiddenMark();
	return addressed(`/api/assets/${encodeURIComponent(item.id)}/thumb`, item.art);
}

export function previewUrl(item: Pictured): string {
	return addressed(`/api/assets/${encodeURIComponent(item.id)}/preview`, item.art);
}

type Clippable = Pick<components['schemas']['AssetSummary'], 'media_type' | 'concealed'> &
	Partial<Pick<components['schemas']['AssetSummary'], 'preview'>>;

export function clipWasBuilt(item: Clippable): boolean {
	if (item.concealed) return false;
	if (!item.preview) return false;
	return item.media_type === 'video' || item.media_type === 'gif';
}

export function rowStillUrl(wallPath: string, item: Pictured): string {
	return addressed(`/api${wallPath}/${encodeURIComponent(item.id)}/thumb`, item.art);
}

interface CoverNamed {
	assetId?: string | null;
	atMs?: number | null;
	uploadId?: string | null;
	icon?: string | null;
	frame?: Frame | null;
}

export function coverUrl(entityPath: string, art?: string | null, cover?: CoverNamed): string {
	const clean = entityPath.split(/[?#]/)[0].replace(/^\/|\/$/g, '');
	const cut = clean.lastIndexOf('/');
	const wall = clean.slice(0, cut);
	const id = clean.slice(cut + 1);
	return addressed(`/api/${wall}/${encodeURIComponent(id)}/cover`, coverToken(art, cover));
}

function coverToken(
	art: string | null | undefined,
	cover: CoverNamed | undefined
): string | null | undefined {
	const framed = cover?.frame ? `.${frameToken(cover.frame)}` : '';
	if (cover?.uploadId) return `${art ?? ''}.${cover.uploadId}${framed}`;
	if (cover?.assetId) {
		const moment = cover.atMs == null ? '' : `.${cover.atMs}`;
		return `${art ?? ''}.${cover.assetId}${moment}${framed}`;
	}
	if (cover?.icon) return `${art ?? ''}.${cover.icon}`;
	return art;
}

export function wholeCoverUrl(entityPath: string, art?: string | null, cover?: CoverNamed): string {
	const address = coverUrl(entityPath, art, { ...cover, frame: null });
	return `${address}${address.includes('?') ? '&' : '?'}whole=1`;
}

export function spriteUrl(item: Pictured): string {
	return addressed(`/api/assets/${encodeURIComponent(item.id)}/sprite`, item.art);
}
