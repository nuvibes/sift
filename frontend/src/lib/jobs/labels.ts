import { sayWhen } from '$lib/shell/when';

export function canRetry(state: string, maxAttempts = 1): boolean {
	return (state === 'failed' || state === 'canceled') && maxAttempts > 0;
}

export function canCancel(state: string): boolean {
	return state === 'queued' || state === 'running' || state === 'blocked';
}

export { sayDuration } from '$lib/shell/duration';

export function offeredWhileViewing(filter: string | null, ...states: string[]): boolean {
	return filter === null || states.includes(filter);
}

export function startsIn(runAfter: number | null | undefined, now: number): string | null {
	if (runAfter === null || runAfter === undefined) return null;
	if (runAfter - now <= 0) return null;
	return `starts ${sayWhen(runAfter, now)}`;
}
