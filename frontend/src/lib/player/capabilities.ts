import type { components } from '$lib/api/schema';

export type Capabilities = Required<components['schemas']['Capabilities']> & {
	video_codecs_maybe: string[];
};

const PROVEN_BY_PLAYING = new Set(['hevc', 'av1']);
const PLAYED_KEY = 'sift.played-codecs';

let cached: Capabilities | null = null;

const VIDEO_PROBES: Array<[string, string[]]> = [
	['h264', ['video/mp4; codecs="avc1.640028"', 'video/mp4; codecs="avc1.42E01E"']],
	[
		'hevc',
		[
			'video/mp4; codecs="hvc1.1.6.L93.B0"',
			'video/mp4; codecs="hev1.1.6.L93.B0"',
			'video/mp4; codecs="hvc1"'
		]
	],
	['av1', ['video/mp4; codecs="av01.0.05M.08"', 'video/mp4; codecs="av01.0.00M.08"']],
	['vp9', ['video/webm; codecs="vp9"', 'video/mp4; codecs="vp09.00.10.08"']],
	['vp8', ['video/webm; codecs="vp8"']]
];

const TEN_BIT_PROBES: Array<[string, string[]]> = [
	['h264', ['video/mp4; codecs="avc1.6E0028"']],
	['hevc', ['video/mp4; codecs="hvc1.2.4.L120.B0"', 'video/mp4; codecs="hev1.2.4.L120.B0"']],
	['av1', ['video/mp4; codecs="av01.0.05M.10"']],
	['vp9', ['video/webm; codecs="vp09.02.10.10"', 'video/mp4; codecs="vp09.02.10.10"']]
];
const AUDIO_PROBES: Array<[string, string[]]> = [
	['aac', ['audio/mp4; codecs="mp4a.40.2"']],
	['opus', ['audio/webm; codecs="opus"', 'audio/mp4; codecs="opus"']],
	['mp3', ['audio/mp4; codecs="mp4a.6B"', 'audio/mpeg']],
	['flac', ['audio/mp4; codecs="flac"', 'audio/flac']],
	['vorbis', ['audio/webm; codecs="vorbis"']]
];

// quirk: canPlayType answers no or maybe to a bare container type, and no browser demuxes Matroska
const MP4_CODECS = [
	'video/mp4; codecs="avc1.42E01E"',
	'video/mp4; codecs="av01.0.05M.08"',
	'video/mp4; codecs="hvc1.1.6.L93.B0"'
];
const CONTAINER_PROBES: Array<[string, string[]]> = [
	['mp4', MP4_CODECS],
	['mov', MP4_CODECS],
	[
		'webm',
		[
			'video/webm; codecs="vp8"',
			'video/webm; codecs="vp09.00.10.08"',
			'video/webm; codecs="av01.0.05M.08"'
		]
	]
];

function supports(type: string, probe: HTMLVideoElement): boolean {
	const mediaSource = globalThis.MediaSource;
	if (mediaSource?.isTypeSupported) {
		try {
			if (mediaSource.isTypeSupported(type)) return true;
		} catch {
			// quirk: Some browsers throw on a malformed type instead of answering no
		}
	}
	try {
		return probe.canPlayType(type) === 'probably';
	} catch {
		return false;
	}
}

function guesses(type: string, probe: HTMLVideoElement): boolean {
	try {
		return probe.canPlayType(type) === 'maybe';
	} catch {
		return false;
	}
}

function detect(probes: Array<[string, string[]]>, probe: HTMLVideoElement): string[] {
	return answers(probes, probe).yes;
}

function answers(
	probes: Array<[string, string[]]>,
	probe: HTMLVideoElement
): { yes: string[]; maybe: string[] } {
	const yes: string[] = [];
	const maybe: string[] = [];
	for (const [name, types] of probes) {
		if (types.some((type) => supports(type, probe))) yes.push(name);
		else if (types.some((type) => guesses(type, probe))) maybe.push(name);
	}
	return { yes, maybe };
}

function playedHere(): Set<string> {
	try {
		const kept: unknown = JSON.parse(localStorage.getItem(PLAYED_KEY) ?? '[]');
		return new Set(Array.isArray(kept) ? kept.filter((one) => typeof one === 'string') : []);
	} catch {
		return new Set();
	}
}

function keepPlayed(played: Set<string>): void {
	try {
		localStorage.setItem(PLAYED_KEY, JSON.stringify([...played]));
	} catch {}
	cached = null;
}

export function played(codec: string | null | undefined, depth: number | null | undefined): void {
	const name = codec?.toLowerCase() ?? '';
	if (!PROVEN_BY_PLAYING.has(name)) return;
	const known = playedHere();
	const tenBit = depth !== null && depth !== undefined && depth > 8;
	if (known.has(name) && (!tenBit || known.has(`${name}:10`))) return;
	known.add(name);
	if (tenBit) known.add(`${name}:10`);
	keepPlayed(known);
}

export function refused(codec: string | null | undefined): void {
	const name = codec?.toLowerCase() ?? '';
	const known = playedHere();
	if (!known.has(name) && !known.has(`${name}:10`)) return;
	known.delete(name);
	known.delete(`${name}:10`);
	keepPlayed(known);
}

function believed(found: { yes: string[]; maybe: string[] }, played: Set<string>, suffix: string) {
	const proved = found.maybe.filter(
		(name) => PROVEN_BY_PLAYING.has(name) && played.has(`${name}${suffix}`)
	);
	return [...found.yes, ...proved];
}

export function capabilities(): Capabilities {
	if (cached) return cached;

	const probe = document.createElement('video');
	const known = playedHere();
	const video = answers(VIDEO_PROBES, probe);
	const videoCodecs = believed(video, known, '');

	cached = {
		video_codecs: videoCodecs,
		video_codecs_10bit: believed(answers(TEN_BIT_PROBES, probe), known, ':10'),
		audio_codecs: detect(AUDIO_PROBES, probe),
		containers: detect(CONTAINER_PROBES, probe),
		video_codecs_maybe: video.maybe.filter((name) => !videoCodecs.includes(name))
	};
	return cached;
}

export function capabilitiesWithout(codec: string | null | undefined): Capabilities {
	const all = capabilities();
	if (!codec) return all;
	const name = codec.toLowerCase();
	return {
		...all,
		video_codecs: all.video_codecs.filter((one) => one !== name),
		video_codecs_10bit: all.video_codecs_10bit.filter((one) => one !== name)
	};
}

export function forget(): void {
	cached = null;
}

// quirk: Chromium may say maybe to an HLS playlist and then refuse streams that hls.js plays
export function playsHlsNatively(): boolean {
	if (typeof globalThis.MediaSource?.isTypeSupported === 'function') return false;
	const probe = document.createElement('video');
	try {
		return probe.canPlayType('application/vnd.apple.mpegurl') !== '';
	} catch {
		return false;
	}
}
