import { sayWindow } from '$lib/shell/when';
import type { BadgeState } from '$lib/components/common/Badge.svelte';
import type { IconName } from '$lib/design/icons';

export interface Mark {
	state: BadgeState;
	label?: string;
	icon?: IconName;
	iconFilled?: boolean;
}

export function badgeOf(status: string): Mark {
	switch (status) {
		case 'blocked':
			return {
				state: 'blocked',
				label: 'Waiting for cookies',
				icon: 'chronic',
				iconFilled: true
			};
		case 'skipped':
			return { state: 'skipped' };
		case 'duplicate':
			return {
				state: 'canceled',
				label: 'Already in library',
				icon: 'toll',
				iconFilled: true
			};
		case 'paused':
		case 'quarantined':
		case 'canceled':
		case 'running':
		case 'queued':
		case 'done':
		case 'failed':
			return { state: status as BadgeState };
		default:
			return { state: 'queued' };
	}
}

export function domainOf(address: string | null | undefined): string | null {
	if (!address) return null;
	try {
		return new URL(address).hostname.replace(/^www\./, '') || null;
	} catch {
		return null;
	}
}

const NAME_CEILING = 46;
const NAME_TAIL = 14;

export function shorten(name: string): string {
	if (name.length <= NAME_CEILING) return name;
	return `${name.slice(0, NAME_CEILING - NAME_TAIL - 1)}\u2026${name.slice(-NAME_TAIL)}`;
}

export function howLong(seconds: number): string {
	return `${sayWindow(seconds, seconds)} left`;
}
