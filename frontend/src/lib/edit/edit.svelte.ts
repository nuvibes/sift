import { api } from '$lib/api/client';
import { lengthClock } from '$lib/shell/duration';
import type { SpriteSheet } from '$lib/player/trickplay';
import type { components } from '$lib/api/schema';

export type EditableAsset = Pick<
	components['schemas']['AssetDetail'],
	'id' | 'media_type' | 'width' | 'height' | 'duration_ms' | 'filename' | 'art' | 'sprite'
>;

export type Operation = components['schemas']['Operation'];

export type Turn = 'right' | 'left' | 'half' | 'mirror' | 'flip';

export type EditStep = components['schemas']['EditStep'];

export type EditRequest = components['schemas']['EditRequest'];

export type EditVerdict = components['schemas']['EditVerdict'];

export type EditStarted = components['schemas']['EditStarted'];

export type EditFrame = components['schemas']['EditFrame'];

export async function frame(assetId: string): Promise<EditFrame> {
	return api.get<EditFrame>(`/assets/${encodeURIComponent(assetId)}/edit/frame`);
}

export async function preflight(assetId: string, request: EditRequest): Promise<EditVerdict> {
	return api.post<EditVerdict>(`/assets/${encodeURIComponent(assetId)}/edit/preflight`, {
		body: request
	});
}

export async function start(assetId: string, request: EditRequest): Promise<EditStarted> {
	return api.post<EditStarted>(`/assets/${encodeURIComponent(assetId)}/edit`, { body: request });
}

export function clock(milliseconds: number): string {
	return lengthClock(Math.max(0, milliseconds) / 1000);
}

type ClipOutcome = { made: true } | { made: false; because: string };

export async function clipTheStretch(
	assetId: string,
	startMs: number,
	durationMs: number,
	options: { asLoop?: boolean } = {}
): Promise<ClipOutcome> {
	if (!Number.isFinite(durationMs) || durationMs <= 0) {
		return { made: false, because: 'Move the start and end further apart.' };
	}
	const request: EditRequest = {
		steps: [
			{
				operation: 'clip',
				start_ms: Math.max(0, Math.round(startMs)),
				duration_ms: Math.round(durationMs)
			}
		],
		as_loop: options.asLoop === true
	};
	try {
		const verdict = await preflight(assetId, request);
		if (!verdict.allowed) {
			return {
				made: false,
				because: verdict.reason || "Sift can't clip this part of the video."
			};
		}
		await start(assetId, request);
		return { made: true };
	} catch {
		return { made: false, because: "Sift couldn't save the clip." };
	}
}
