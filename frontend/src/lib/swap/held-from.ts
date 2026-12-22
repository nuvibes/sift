import { deviceWords } from '$lib/components/swap/manifest';
import type { HeldFrom } from '$lib/components/swap/swap';
import type { ToastPiece } from '$lib/components/common/toast-pieces';
import { counted } from '$lib/entity/entity-counts';

/** The devices the line has room to name. */
const MOST_NAMED = 3;

/**
 * Where held faces came from, after the count: up to three devices by name, any more counted and
 * named by a press, and "from a swap" when no device is known (faces from a swap History no longer has).
 */
export function fromWords(devices: readonly HeldFrom[]): ToastPiece[] {
	if (devices.length === 0) return [{ text: 'from a swap' }];
	const names = devices.map((one) => deviceWords(one.name, one.device) ?? one.device);
	if (names.length === 1) return [{ text: `from ${names[0]}` }];
	const listed = (some: readonly string[]) => `from swaps with ${some.join(', ')}`;
	if (names.length <= MOST_NAMED)
		return [{ text: `${listed(names.slice(0, -1))} and ${names[names.length - 1]}` }];
	const rest = names.slice(MOST_NAMED - 1);
	return [
		{ text: listed(names.slice(0, MOST_NAMED - 1)) },
		{
			text: `${counted(rest.length)} more devices`,
			lead: ' and ',
			rest: rest.map((name, at) => ({ text: (at === rest.length - 1 ? ' and ' : ', ') + name }))
		}
	];
}
