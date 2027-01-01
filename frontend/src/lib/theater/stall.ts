// quirk: A stalled video stream fires neither ended nor error

import type { PlaybackPlan } from '$lib/player/playback';

export const STALL_MS = 12_000;

export const CONVERTED_STALL_MS = 45_000;

export const STALLED_WORDS = 'This file stopped loading.';

export function stallLimit(plan: Pick<PlaybackPlan, 'route'> | null): number {
	return plan === null || plan.route === 'direct' ? STALL_MS : CONVERTED_STALL_MS;
}

interface StallWatch {
	waiting(): void;
	moving(): void;
	stop(): void;
}

export function watchForStalls(onstall: () => void, limit: () => number): StallWatch {
	let clock: ReturnType<typeof setTimeout> | null = null;
	const stop = () => {
		if (clock !== null) clearTimeout(clock);
		clock = null;
	};
	return {
		waiting() {
			if (clock !== null) return;
			clock = setTimeout(() => {
				clock = null;
				onstall();
			}, limit());
		},
		moving: stop,
		stop
	};
}
