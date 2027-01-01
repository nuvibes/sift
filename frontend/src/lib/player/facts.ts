import * as facts from '$lib/library/facts';
import type { components } from '$lib/api/schema';

const UNKNOWN = 'Unknown';

export type FileFacts = Pick<
	components['schemas']['AssetDetail'],
	'width' | 'height' | 'container' | 'size_bytes' | 'vcodec' | 'acodec' | 'fps' | 'bit_depth'
>;

export function codecs(file: FileFacts | null | undefined): string {
	const picture = facts.codec(file?.vcodec);
	const sound = facts.codec(file?.acodec);
	if (picture && sound) return `${picture} / ${sound}`;
	return picture ?? sound ?? UNKNOWN;
}

export function rate(file: FileFacts | null | undefined): string {
	return facts.rate(file?.fps) ?? UNKNOWN;
}

export function ratio(file: FileFacts | null | undefined): string {
	const across = file?.width;
	const down = file?.height;
	if (!across || !down || across <= 0 || down <= 0) return UNKNOWN;
	let a = Math.round(across);
	let b = Math.round(down);
	while (b) [a, b] = [b, a % b];
	const w = Math.round(across / a);
	const h = Math.round(down / a);
	if (w <= 32 && h <= 32) return `${w}:${h}`;
	return `${(across / down).toFixed(2)}:1`;
}

export function bitrate(file: FileFacts | null | undefined, seconds: number): string {
	const bytes = file?.size_bytes;
	if (!bytes || bytes <= 0 || !Number.isFinite(seconds) || seconds <= 0) return UNKNOWN;
	const bits = (bytes * 8) / seconds;
	if (bits >= 1_000_000) return `${(bits / 1_000_000).toFixed(1)} Mbps`;
	return `${Math.round(bits / 1000)} kbps`;
}

export function depth(file: FileFacts | null | undefined): string {
	return facts.depth(file?.bit_depth) ?? UNKNOWN;
}

export function size(bytes: number | null | undefined): string {
	return facts.size(bytes) ?? UNKNOWN;
}

export function playingAs(route: string | null | undefined, copy?: string | null): string {
	if (route === 'direct') return 'Direct play';
	if (route === 'remux') return copy === 'repaired' ? 'Remuxing (repaired)' : 'Remuxing';
	if (route === 'transcode') return 'Transcoding';
	if (route === 'unread') return 'Not processed yet';
	return 'Not yet';
}

export function dimensions(
	across: number | null | undefined,
	down: number | null | undefined
): string {
	return facts.dimensions(across, down) ?? UNKNOWN;
}

export function bufferedAhead(
	media: HTMLVideoElement | null | undefined,
	position: number
): number {
	if (!media || media.buffered === undefined || media.buffered.length === 0) return 0;
	for (let range = 0; range < media.buffered.length; range += 1) {
		if (media.buffered.start(range) <= position && position <= media.buffered.end(range)) {
			return Math.max(0, media.buffered.end(range) - position);
		}
	}
	return 0;
}

export { clock } from '$lib/shell/duration';

function repairWords(state: string | null | undefined): string {
	if (state === 'repaired') return REPAIRED_WORDS;
	if (state === 'pending') {
		return (
			'This video may stutter when you skip through it until Sift finishes creating an optimized copy. ' +
			"The copy has the same quality, and the original file doesn't change."
		);
	}
	if (state === 'off') {
		return (
			'This video may stutter when you skip through it. To let Sift create an optimized copy, ' +
			'turn on Repair videos that stutter when skipping.'
		);
	}
	return '';
}

export const REPAIRED_WORDS =
	'This is an optimized copy that plays smoothly when you skip. The quality is the same. ' +
	"The original file doesn't change.";

export function noticeWords(
	plan: { route: string; reason: string; streamable?: boolean } | null | undefined,
	repair: string | null | undefined
): string {
	if (plan && plan.route === 'transcode' && plan.streamable === false) return '';
	if (plan && plan.route !== 'direct' && plan.route !== 'unread') return plan.reason;
	return repairWords(repair);
}

export function noticeLabel(
	plan: { route: string } | null | undefined,
	repair: string | null | undefined
): string {
	if (plan && plan.route === 'transcode') return 'Why Sift is transcoding this file';
	if (plan && plan.route === 'remux') return 'Why this file is playing from a copy';
	return repairLabel(repair);
}

function repairLabel(state: string | null | undefined): string {
	return state === 'off'
		? 'Why this file stutters when you skip'
		: 'Why this file is playing from a copy';
}
