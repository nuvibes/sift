import type { components } from '$lib/api/schema';
import type { Box, Frame as Space } from '$lib/edit/geometry';

export type Frame = components['schemas']['CoverFrame'];

export const COVER_RATIO = 3 / 4;

export interface CoverMore {
	frame?: Frame | null;
	uploadId?: string | null;
}

export function coverBody(assetId: string | null, atMs: number | null, more?: CoverMore) {
	return {
		asset_id: more?.uploadId ? null : assetId,
		at_ms: more?.uploadId ? null : atMs,
		upload_id: more?.uploadId ?? null,
		frame: more?.frame ?? null
	};
}

export const MAX_ZOOM = 4;

const PLACES = 4;
const SCALE = 10 ** PLACES;

const SAME = 5e-4;

function round(value: number): number {
	return Math.round(value * SCALE) / SCALE;
}

function clamp(value: number, low: number, high: number): number {
	return Math.min(Math.max(value, low), high);
}

export function largest(aspect: number, ratio: number): { w: number; h: number } {
	if (!(aspect > 0) || !(ratio > 0)) return { w: 1, h: 1 };
	return aspect >= ratio ? { w: ratio / aspect, h: 1 } : { w: 1, h: aspect / ratio };
}

export function framed(aspect: number, ratio: number, zoom: number, cx: number, cy: number): Frame {
	const most = largest(aspect, ratio);
	const z = clamp(Number.isFinite(zoom) ? zoom : 1, 1, MAX_ZOOM);
	const w = most.w / z;
	const h = most.h / z;
	const x = clamp(cx - w / 2, 0, 1 - w);
	const y = clamp(cy - h / 2, 0, 1 - h);
	return { x: round(x), y: round(y), w: round(w), h: round(h) };
}

export function centred(aspect: number, ratio: number): Frame {
	return framed(aspect, ratio, 1, 0.5, 0.5);
}

export function zoomOf(frame: Frame, aspect: number, ratio: number): number {
	const most = largest(aspect, ratio);
	return frame.w > 0 ? clamp(most.w / frame.w, 1, MAX_ZOOM) : 1;
}

export function opening(frame: Frame | null | undefined, aspect: number, ratio: number): Frame {
	if (!frame) return centred(aspect, ratio);
	const shape = frame.h > 0 ? (frame.w * aspect) / frame.h : 0;
	const inside =
		frame.x >= 0 && frame.y >= 0 && frame.x + frame.w <= 1 + SAME && frame.y + frame.h <= 1 + SAME;
	if (inside && Math.abs(shape - ratio) <= ratio * 0.01) return { ...frame };
	return framed(
		aspect,
		ratio,
		zoomOf(frame, aspect, ratio),
		frame.x + frame.w / 2,
		frame.y + frame.h / 2
	);
}

export function sameFrame(a: Frame | null | undefined, b: Frame | null | undefined): boolean {
	if (!a || !b) return !a && !b;
	return (
		Math.abs(a.x - b.x) < SAME &&
		Math.abs(a.y - b.y) < SAME &&
		Math.abs(a.w - b.w) < SAME &&
		Math.abs(a.h - b.h) < SAME
	);
}

export function isCentred(frame: Frame, aspect: number, ratio: number): boolean {
	return sameFrame(frame, centred(aspect, ratio));
}

export function frameToken(frame: Frame): string {
	return `f${[frame.x, frame.y, frame.w, frame.h].map((one) => Math.round(one * SCALE)).join('-')}`;
}

export function coverSpace(aspect: number): Space {
	const safe = aspect > 0 && Number.isFinite(aspect) ? aspect : 1;
	return { width: Math.max(1, Math.round(SCALE * safe)), height: SCALE };
}

export function boxOf(frame: Frame, space: Space): Box {
	return {
		left: frame.x * space.width,
		top: frame.y * space.height,
		width: frame.w * space.width,
		height: frame.h * space.height
	};
}

export function windowOf(box: Box, space: Space): Frame {
	if (!(space.width > 0) || !(space.height > 0)) return { x: 0, y: 0, w: 1, h: 1 };
	const w = clamp(box.width / space.width, 0, 1);
	const h = clamp(box.height / space.height, 0, 1);
	return {
		x: round(clamp(box.left / space.width, 0, 1 - w)),
		y: round(clamp(box.top / space.height, 0, 1 - h)),
		w: round(w),
		h: round(h)
	};
}

export function atLeast(next: Frame, was: Frame, aspect: number, ratio: number): Frame {
	const most = largest(aspect, ratio);
	const w = most.w / MAX_ZOOM;
	const h = most.h / MAX_ZOOM;
	if (next.w >= w - SAME && next.h >= h - SAME) return next;
	const rightHeld = Math.abs(next.x + next.w - (was.x + was.w)) < SAME;
	const bottomHeld = Math.abs(next.y + next.h - (was.y + was.h)) < SAME;
	const x = rightHeld ? next.x + next.w - w : next.x;
	const y = bottomHeld ? next.y + next.h - h : next.y;
	return {
		x: round(clamp(x, 0, 1 - w)),
		y: round(clamp(y, 0, 1 - h)),
		w: round(w),
		h: round(h)
	};
}
