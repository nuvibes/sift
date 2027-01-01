import { cubicOut } from 'svelte/easing';

export const NUDGE_FIRST_MS = 160;
export const NUDGE_LAST_MS = 20;
export const NUDGE_TICKS = 24;

export function nudgeDelay(tick: number): number {
	const at = Math.min(Math.max(tick, 0), NUDGE_TICKS) / NUDGE_TICKS;
	return Math.round(NUDGE_FIRST_MS - (NUDGE_FIRST_MS - NUDGE_LAST_MS) * cubicOut(at));
}
