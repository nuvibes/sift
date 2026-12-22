import { deviceWords } from '$lib/components/swap/manifest';
import type { HeldFrom } from '$lib/components/swap/swap';
import { counted } from '$lib/entity/entity-counts';

/** The devices the line has room to name. */
const MOST_NAMED = 3;

/**
 * Where held faces came from, after the count: up to three devices by name, any more counted,
 * and "from a swap" when no device is known (faces from a swap History no longer has).
 */
export function fromWords(devices: readonly HeldFrom[]): string {
	if (devices.length === 0) return 'from a swap';
	const names = devices.map((one) => deviceWords(one.name, one.device) ?? one.device);
	if (names.length === 1) return `from ${names[0]}`;
	const last =
		names.length > MOST_NAMED
			? `${counted(names.length - MOST_NAMED + 1)} more devices`
			: names[names.length - 1];
	const first = names.slice(0, Math.min(names.length, MOST_NAMED) - 1);
	return `from swaps with ${first.join(', ')} and ${last}`;
}
