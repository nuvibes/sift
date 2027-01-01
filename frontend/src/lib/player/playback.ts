import Hls from 'hls.js';
// quirk: hls.js starts its worker from a blob: address unless workerPath names a file
import hlsWorker from 'hls.js/dist/hls.worker.js?url';
import { api } from '$lib/api/client';
import {
	capabilities,
	capabilitiesWithout,
	playsHlsNatively,
	type Capabilities
} from '$lib/player/capabilities';
import type { components } from '$lib/api/schema';
import { fetchSettingValues } from '$lib/settings-ui/settings';
import { dwell, LOOP_MODE_KEY } from '$lib/player/dwell.svelte';
import { loudness } from '$lib/player/loudness.svelte';
import { DEFAULT_LOOP_MODE, isLoopMode } from '$lib/player/loop-modes';

export type Route = 'direct' | 'remux' | 'transcode' | 'unread';

export type Quality = components['schemas']['Quality'];

export type PlaybackPlan = components['schemas']['PlaybackPlan'];

const PLAN_TIMEOUT_MS = 15_000;

export function planFor(
	id: string,
	reported: Capabilities = capabilities(),
	{ fallback = false }: { fallback?: boolean } = {}
): Promise<PlaybackPlan> {
	return api.post<PlaybackPlan>(`/assets/${id}/playback`, {
		body: reported,
		...(fallback ? { query: { fallback: true } } : {}),
		signal: AbortSignal.timeout(PLAN_TIMEOUT_MS)
	});
}

export function planForWithout(
	id: string,
	codec: string | null | undefined
): Promise<PlaybackPlan> {
	return planFor(id, capabilitiesWithout(codec));
}

export const VOLUME_KEY = 'playback.volume';
export const MUTED_KEY = 'playback.muted';

/* WHY NOT FOLLOWED: the player asks again on `settingChanges` (`Player.svelte`), and it is a screen. */
export async function readPlaybackPreferences(): Promise<boolean | null> {
	try {
		const values = await fetchSettingValues();
		const mode = values.get(LOOP_MODE_KEY);
		dwell.repeats(isLoopMode(mode) ? mode : DEFAULT_LOOP_MODE);
		loudness.heard(values.get(VOLUME_KEY));
		const off = values.get(MUTED_KEY);
		return off === true || off === 'true' || off === 1 || off === '1';
	} catch {
		return null;
	}
}

export function directFailure(video: HTMLVideoElement): string {
	const code = video.error?.code;
	if (code === MEDIA_ERR_SRC_NOT_SUPPORTED || code === MEDIA_ERR_DECODE) {
		return "Your browser couldn't play this file.";
	}
	if (code === MEDIA_ERR_NETWORK) return 'Sift lost the connection while loading this file.';
	return 'This file stopped before it could play.';
}

const MEDIA_ERR_NETWORK = 2;
const MEDIA_ERR_DECODE = 3;
const MEDIA_ERR_SRC_NOT_SUPPORTED = 4;

const END_MARGIN = 0.25;

export function startAt(resumeMs: number | null | undefined, duration: number): number | null {
	if (!resumeMs || resumeMs <= 0) return null;
	if (!Number.isFinite(duration) || duration <= 0) return null;
	const latest = Math.max(0, duration - END_MARGIN);
	const wanted = Math.min(resumeMs / 1000, latest);
	return wanted > 0 ? wanted : null;
}

export interface Attachment {
	detach: () => void;
}

export function attach(
	video: HTMLVideoElement,
	plan: PlaybackPlan,
	onfail?: (message: string) => void
): Attachment {
	if (plan.route !== 'transcode' || playsHlsNatively()) {
		const broke = () => onfail?.(directFailure(video));
		video.addEventListener('error', broke);
		video.src = plan.url;
		return {
			detach() {
				video.removeEventListener('error', broke);
				video.removeAttribute('src');
				video.load();
			}
		};
	}

	const hls = new Hls({
		maxBufferLength: 30,
		maxMaxBufferLength: 60,
		workerPath: hlsWorker,
		fragLoadingTimeOut: 30_000,
		manifestLoadingTimeOut: 20_000,
		xhrSetup(xhr) {
			xhr.withCredentials = true;
		}
	});

	hls.on(Hls.Events.ERROR, (_event, data) => {
		if (!data.fatal) return;
		if (data.type === Hls.ErrorTypes.NETWORK_ERROR) {
			hls.startLoad();
			return;
		}
		if (data.type === Hls.ErrorTypes.MEDIA_ERROR) {
			hls.recoverMediaError();
			return;
		}
		hls.destroy();
		onfail?.('This video stopped playing.');
	});

	hls.loadSource(plan.url);
	hls.attachMedia(video);

	return {
		detach() {
			hls.destroy();
		}
	};
}

export function afterTheFrame(video: HTMLVideoElement | null, go: () => void): void {
	if (video && typeof video.requestVideoFrameCallback === 'function')
		video.requestVideoFrameCallback(() => go());
	else go();
}

export function hlsIsSupported(): boolean {
	return Hls.isSupported();
}

// quirk: A browser rejects a refused play(), but jsdom throws before there is a promise
export function requestPlay(video: HTMLVideoElement): void {
	try {
		const started: unknown = video.play();
		if (started instanceof Promise) void started.catch(() => undefined);
	} catch {}
}

export function changeQuality(
	video: HTMLVideoElement,
	current: Attachment,
	plan: PlaybackPlan,
	quality: Quality,
	onfail?: (message: string) => void
): Attachment {
	const at = video.currentTime;
	const wasPlaying = !video.paused;
	current.detach();

	const preload = video.preload;
	if (preload === 'none') video.preload = 'metadata';
	const attachment = attach(video, { ...plan, url: quality.url, route: quality.route }, onfail);
	const restore = () => {
		video.removeEventListener('loadedmetadata', restore);
		video.preload = preload;
		if (Number.isFinite(at) && at > 0 && Number.isFinite(video.duration) && at < video.duration) {
			video.currentTime = at;
		}
		// quirk: A browser fires autoplay again when a video is given a new source, even one that was paused
		if (wasPlaying) requestPlay(video);
		else video.pause();
	};
	video.addEventListener('loadedmetadata', restore);
	return attachment;
}
