import { loudness } from '$lib/player/loudness.svelte';
import { dwell } from '$lib/player/dwell.svelte';
import { run } from '$lib/player/run.svelte';
import { requestPlay, type PlaybackPlan, type Quality } from '$lib/player/playback';
import { toggleShuffle } from '$lib/player/asset-view';
import { nextLoopMode, type LoopMode } from '$lib/player/loop-modes';
import { SKIP_SECONDS } from '$lib/player/skip';
import {
	matches,
	shortcut,
	type Actions,
	type Asked,
	type PlayerAction
} from '$lib/shell/shortcuts';
import { fillEcho, muteEcho, playEcho, skipEcho, volumeEcho, type Echo } from '$lib/theater/echoes';
import type { getStage } from './stage.svelte';

type Stage = NonNullable<ReturnType<typeof getStage>>;

const VOLUME_STEP = 10;
const VOLUME_NUDGE = 2;

interface PlayerParts {
	video(): HTMLVideoElement | null;
	frame(): Stage | null;
	watching(): string;
	loop(): LoopMode;
	muted(): boolean;
	plan(): PlaybackPlan | null;
	choosable(): boolean;
	savable(): boolean;
	canOpen(): boolean;
	previous(): (() => void) | undefined;
	next(): (() => void) | undefined;
	toggle(): void;
	seekBy(seconds: number): void;
	toggleMute(): void;
	resetZoom(): void;
	setLoop(mode: LoopMode): void;
	saveLoop(): void;
	clipTheLast(seconds: number): void;
	randomize(): void;
	pickQuality(quality: Quality): void;
	markPoint(): void;
	toMini(bar?: boolean): void;
	audioOffered(): boolean;
	echo(what: Echo): void;
	pressed(which: 'repeat' | 'shuffle' | 'loop'): void;
}

function pressable(target: EventTarget | null): boolean {
	const element = target as HTMLElement | null;
	return element?.tagName === 'BUTTON' || element?.tagName === 'A';
}

export class PlayerKeys {
	private holdingM = false;
	private usedM = false;
	private parts: PlayerParts;
	readonly actions: Actions<PlayerAction>;

	constructor(parts: PlayerParts) {
		this.parts = parts;
		this.actions = this.table();
	}

	private louder(by: number): void {
		loudness.set(loudness.level + by);
		this.parts.frame()?.wake();
	}

	private louderWhileM({ key }: Asked, by: number): boolean {
		if (key === null || !this.holdingM) return false;
		this.usedM = true;
		const before = loudness.level;
		this.louder(by);
		this.parts.echo(volumeEcho(before, loudness.level));
		return true;
	}

	private stepTo(go: (() => void) | undefined): boolean {
		if (!go) return false;
		go();
		return true;
	}

	private table(): Actions<PlayerAction> {
		const p = this.parts;
		return {
			'player.playPause': ({ key, value }) => {
				const video = p.video();
				if (key !== null) {
					if (pressable(key.target)) return false;
					p.toggle();
					if (video) p.echo(playEcho(video.paused));
					return true;
				}
				if (!video) return false;
				if (value === 1 && video.paused) requestPlay(video);
				if (value === 0 && !video.paused) video.pause();
				return true;
			},
			'player.louder': (asked) => this.louderWhileM(asked, VOLUME_STEP),
			'player.quieter': (asked) => this.louderWhileM(asked, -VOLUME_STEP),
			'player.louderABit': (asked) => this.louderWhileM(asked, VOLUME_NUDGE),
			'player.quieterABit': (asked) => this.louderWhileM(asked, -VOLUME_NUDGE),
			'player.volumeTo': ({ value }) => {
				if (value === null) return false;
				loudness.set(value);
				p.frame()?.wake();
				return true;
			},
			'player.previous': () => this.stepTo(p.previous()),
			'player.next': () => this.stepTo(p.next()),
			'player.back': ({ key, value }) => {
				p.seekBy(-(value ?? SKIP_SECONDS));
				if (key !== null) p.echo(skipEcho(-(value ?? SKIP_SECONDS)));
				return true;
			},
			'player.forward': ({ key, value }) => {
				p.seekBy(value ?? SKIP_SECONDS);
				if (key !== null) p.echo(skipEcho(value ?? SKIP_SECONDS));
				return true;
			},
			'player.seekTo': ({ value }) => {
				const video = p.video();
				if (value === null || !video) return false;
				p.seekBy(value - video.currentTime);
				return true;
			},
			'player.mute': ({ key, value }) => {
				if (key !== null) {
					if (!key.repeat) {
						this.holdingM = true;
						this.usedM = false;
					}
					return true;
				}
				const video = p.video();
				if (!video) return false;
				if (video.muted !== (value === 1)) p.toggleMute();
				return true;
			},
			'player.fill': ({ key }) => {
				const frame = p.frame();
				if (!frame) return false;
				p.resetZoom();
				const filling = !frame.isFullscreen;
				frame.toggleFullscreen();
				if (key !== null) p.echo(fillEcho(filling));
				return true;
			},
			'player.repeat': ({ key, value }) => {
				if (key === null && value !== null) return dwell.chooseAt(value);
				p.setLoop(nextLoopMode(p.loop()));
				p.pressed('repeat');
				return true;
			},
			'player.shuffle': ({ key, value }) => {
				if (key === null && value !== null && run.shuffle === (value === 1)) return true;
				toggleShuffle(p.watching());
				if (key !== null) p.pressed('shuffle');
				return true;
			},
			'player.saveLoop': () => {
				if (!p.savable()) return false;
				p.saveLoop();
				return true;
			},
			'player.clip': ({ value }) => {
				if (value === null || !p.video()) return false;
				p.clipTheLast(value);
				return true;
			},
			'player.random': () => {
				if (!p.canOpen()) return false;
				p.randomize();
				return true;
			},
			'player.quality': ({ value }) => {
				const rung = value === null || !p.choosable() ? undefined : p.plan()?.qualities?.[value];
				if (!rung) return false;
				p.pickQuality(rung);
				return true;
			},
			'player.loop': () => {
				p.markPoint();
				p.pressed('loop');
				return true;
			},
			'player.corner': () => {
				p.toMini();
				return true;
			},
			'player.audioOnly': () => {
				if (!p.audioOffered()) return false;
				p.toMini(true);
				return true;
			}
		};
	}

	keyup(event: KeyboardEvent): void {
		if (!shortcut('player.mute').keys.includes(event.key)) return;
		this.holdingM = false;
		if (this.usedM || !matches(event, 'player.mute')) return;
		this.parts.toggleMute();
		this.parts.echo(muteEcho(this.parts.muted()));
	}
}
