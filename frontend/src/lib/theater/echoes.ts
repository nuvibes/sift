import type { IconName } from '$lib/design/icons';
import { ACTS } from '$lib/player/acts';
import { SKIP_SECONDS } from '$lib/player/skip';

export interface Echo {
	icon: IconName;
	label: string;
	detail?: string;
	muted?: boolean;
}

export interface CellEcho extends Echo {
	press: number;
}

export function noteEcho(
	into: Record<string, CellEcho>,
	keys: readonly string[],
	echo: Echo
): void {
	for (const key of keys) {
		into[key] = { ...echo, press: (into[key]?.press ?? 0) + 1 };
	}
}

export function volumeWords(by: number, total: number): string {
	return `${by > 0 ? '+' : ''}${by} (${total})`;
}

export function rateWords(rate: number): string {
	return `${Number(rate.toFixed(2))}x`;
}

export function volumeEcho(before: number, now: number): Echo {
	return {
		icon: now === 0 ? 'volume_off' : 'volume_up',
		label: 'Volume',
		detail: volumeWords(now - before, now),
		muted: now === 0
	};
}

export function muteEcho(silent: boolean): Echo {
	return {
		icon: silent ? 'volume_off' : 'volume_up',
		label: silent ? 'Muted' : 'Sound on',
		muted: silent
	};
}

export function playEcho(paused: boolean): Echo {
	return { icon: paused ? 'pause' : 'play_arrow', label: paused ? 'Paused' : 'Playing' };
}

export function skipEcho(by: number): Echo {
	const five = Math.abs(by) === SKIP_SECONDS;
	return {
		icon: by < 0 ? (five ? 'replay_5' : 'fast_rewind') : five ? 'forward_5' : 'fast_forward',
		label: by < 0 ? 'Back' : 'Forward',
		detail: `${by > 0 ? '+' : ''}${by}s`
	};
}

export function fillEcho(filling: boolean): Echo {
	return filling
		? { icon: 'fullscreen', label: ACTS.fullScreen }
		: { icon: 'fullscreen_exit', label: ACTS.leaveFullScreen };
}
