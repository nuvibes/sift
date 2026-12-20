import { deviceWords } from '$lib/components/swap/manifest';
import type { HeldFrom } from '$lib/components/swap/swap';

/**
 * Where held faces came from, after the count: "from DESK (ABCD-1234)" for one device, "from
 * swaps with 2 devices" for more, and "from a swap" when no device is known (faces from a swap
 * History no longer has).
 */
export function fromWords(devices: readonly HeldFrom[]): string {
	if (devices.length === 0) return 'from a swap';
	if (devices.length === 1) return `from ${deviceWords(devices[0].name, devices[0].device)}`;
	return `from swaps with ${devices.length.toLocaleString()} devices`;
}

/** How many chips of one kind the drawer shows before the rest wait behind a press. */
export const SHOWN_FOLDED = 12;

/** How many more each press on "Show more" brings out. */
export const SHOWN_STEP = 48;
