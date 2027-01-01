import { sayWindow } from '$lib/shell/when';

export function describeWait(seconds: number): string {
	return `${sayWindow(seconds, seconds)} left`;
}
