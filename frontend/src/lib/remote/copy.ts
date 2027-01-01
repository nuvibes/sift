// SPDX-License-Identifier: AGPL-3.0-or-later
import type { ScreenOut } from './wire';
import { SKIP_SECONDS } from '$lib/player/skip';
import { ACTS } from '$lib/player/acts';
import { sayLength } from '$lib/shell/duration';

export const COPY = {
	title: 'Remote',
	emptyTitle: 'Nothing to control',
	empty:
		"Open a video or Theater in the Sift app to control it from here. You need to sign in as the same User on both. To control a browser tab, turn on Let your phone control this browser in that browser's Settings > Playback.",
	screens: 'Screens',
	notOffering:
		"You're signed in on another browser, but it doesn't allow Remote. In that browser, turn on Settings > Playback > Remote > Let your phone control this browser.",
	hidden: 'Something hidden is playing',
	playing: 'Playing',
	paused: 'Paused',
	wall: 'Theater wall',
	player: 'Player',
	position: 'Position',
	positionOfEvery: 'Choose one cell to skip through, because each cell has a different length.',
	volume: 'Volume',
	previous: ACTS.previous,
	next: ACTS.next,
	play: ACTS.play,
	pause: ACTS.pause,
	back: `Back ${SKIP_SECONDS} seconds`,
	forward: `Forward ${SKIP_SECONDS} seconds`,
	mute: ACTS.mute,
	unmute: ACTS.unmute,
	fill: ACTS.fullScreen,
	corner: ACTS.miniPlayer,
	playAll: ACTS.playEverything,
	pauseAll: ACTS.pauseEverything,
	silenceAll: ACTS.muteEverything,
	soundOn: ACTS.unmuteEverything,
	cells: 'Cells',
	everyCell: ACTS.everyCell,
	layouts: 'Layouts',
	presets: 'Saved Layouts',
	noPresets: 'No Saved Layouts yet',
	oneMore: 'One more',
	drawer: 'More controls',
	clip: ACTS.clip,
	screenshot: ACTS.screenshot,
	quality: ACTS.quality,
	oneSize: 'This file has one size',
	shuffle: ACTS.shuffle,
	randomize: ACTS.randomize,
	saveLoop: ACTS.saveLoop,
	markBoth: 'Mark both ends of a loop to save it',
	stats: ACTS.stats,
	solo: 'Hear only this cell',
	timer: 'Play the next file after',
	noTimer: 'No timer',
	fillAtTheDesk: 'You can only turn on full screen from that screen',
	screenshotAtTheDesk: 'You can only take a screenshot from that screen',
	statsAtTheDesk: 'Stats for nerds opens on that screen',
	notHere: "This control isn't available for what's playing"
} as const;

export const LOOP_STEPS = ['Set the loop start', 'Set the loop end', 'Clear the loop'] as const;

export const TIMER_SECONDS = [0, 10, 30, 60, 300] as const;

export function timerWords(seconds: number): string {
	if (seconds === 0) return COPY.noTimer;
	return `After ${sayLength(seconds)}`;
}

export function clipWords(seconds: number): string {
	return `Last ${seconds} seconds`;
}

export function counterName(count: number): string {
	return `O counter: ${count}`;
}

export function cellLabel(index: number): string {
	return `Cell ${index + 1}`;
}

export function whatPlays(
	screen: Pick<ScreenOut, 'file' | 'hidden'>,
	names: Readonly<Record<string, string>>
): string | null {
	if (screen.hidden) return COPY.hidden;
	return screen.file === null ? null : (names[screen.file] ?? null);
}
