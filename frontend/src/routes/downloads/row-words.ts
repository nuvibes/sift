import { sayWindow } from '$lib/shell/when';
import type { BadgeState } from '$lib/components/common/Badge.svelte';
import type { IconName } from '$lib/design/icons';

/* The words on a row of the downloads list. */

// The status the ledger and its job settle on, said the one way the whole app says it.
/* What the badge is told: the state, and the two things a screen may know better than the
   state does. */
export interface Mark {
	state: BadgeState;
	label?: string;
	icon?: IconName;
	iconFilled?: boolean;
}

export function badgeOf(status: string): Mark {
	switch (status) {
		/* A download is only ever blocked on COOKIES, so it says so and draws the waiting
		   glyph rather than the general stop a job would. */
		case 'blocked':
			return {
				state: 'blocked',
				label: 'Waiting for cookies',
				icon: 'chronic',
				iconFilled: true
			};
		/* Neither of these is really a cancellation, which is why each carries its own mark
		   over the grey that state gives it: one is a step past, and one is a repeat. */
		case 'skipped':
			return { state: 'canceled', label: 'Skipped', icon: 'skip_next' };
		case 'duplicate':
			return {
				state: 'canceled',
				label: 'Already in library',
				icon: 'toll',
				iconFilled: true
			};
		// Amber, not red. The download worked and the file was quarantined on the way in, so
		// this is not something to try again: the same bytes would arrive and be quarantined
		// again.
		/* Nothing is overridden for a held row: "Paused" is the word the Jobs list says for the
		   same state, and a second wording of it here would be the drift `Badge` exists to stop. */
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

/** The host, for an address the server could not name at all. */
export function domainOf(address: string | null | undefined): string | null {
	if (!address) return null;
	try {
		return new URL(address).hostname.replace(/^www\./, '') || null;
	} catch {
		return null;
	}
}

/* Cut in the MIDDLE, so the extension survives. */
const NAME_CEILING = 46;
const NAME_TAIL = 14;

export function shorten(name: string): string {
	if (name.length <= NAME_CEILING) return name;
	return `${name.slice(0, NAME_CEILING - NAME_TAIL - 1)}\u2026${name.slice(-NAME_TAIL)}`;
}

export function size(bytes: number): string {
	if (bytes >= 1_000_000_000) return `${(bytes / 1_000_000_000).toFixed(1)} GB`;
	if (bytes >= 1_000_000) return `${(bytes / 1_000_000).toFixed(1)} MB`;
	if (bytes >= 1000) return `${Math.round(bytes / 1000)} KB`;
	return `${bytes} B`;
}

/** A size nobody is sure of, with the false precision taken off. */
export function roughly(bytes: number): string {
	if (bytes >= 1_000_000_000) return `${(bytes / 1_000_000_000).toFixed(1)} GB`;
	if (bytes >= 1_000_000) return `${Math.round(bytes / 1_000_000)} MB`;
	return size(bytes);
}

/** The one estimate formatter's window, from the transfer's own rate. */
export function howLong(seconds: number): string {
	return `${sayWindow(seconds, seconds)} left`;
}
