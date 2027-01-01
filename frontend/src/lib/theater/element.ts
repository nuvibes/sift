export const OWNED = [
	'muted',
	'volume',
	'loop',
	'preload',
	'autoplay',
	'playsInline',
	'playbackRate'
] as const;

export interface Owned {
	muted: boolean;
	volume: number;
	rate: number;
}

export function settle(video: HTMLVideoElement, owned: Owned): void {
	video.muted = owned.muted;
	video.volume = Math.min(1, Math.max(0, owned.volume));
	video.loop = false;
	video.preload = 'none';
	video.autoplay = false;
	video.playsInline = true;
	video.playbackRate = owned.rate > 0 ? owned.rate : 1;
}
