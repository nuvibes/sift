// SPDX-License-Identifier: AGPL-3.0-or-later
/* The filter types a person pinned to the top of a wall's add-a-filter list: first, in the order
 * pinned, the rest as the list had them. Kept per User and per wall (`interface-state`). */

import { pinnedFilterTypes, rememberPinnedFilterTypes } from '$lib/shell/interface-state.svelte';
import type { Subject } from './facet-labels';

/** The options with the pinned ones first, in pin order; a pin the list no longer has is skipped. */
export function pinnedFirst<Option extends { value: string }>(
	options: readonly Option[],
	pins: readonly string[]
): Option[] {
	const byValue = new Map(options.map((option) => [option.value, option]));
	const first = pins.flatMap((pin) => byValue.get(pin) ?? []);
	return [...first, ...options.filter((option) => !pins.includes(option.value))];
}

/** Pinned last when it was not, taken out when it was. */
export function togglePin(pins: readonly string[], value: string): string[] {
	return pins.includes(value) ? pins.filter((one) => one !== value) : [...pins, value];
}

/** The pin control one wall's list draws: read and written through the User's own record. */
export function filterPins(wall: Subject) {
	return {
		pinned: (value: string): boolean => pinnedFilterTypes(wall).includes(value),
		toggle: (value: string): void =>
			rememberPinnedFilterTypes(wall, togglePin(pinnedFilterTypes(wall), value)),
		order: <Option extends { value: string }>(options: readonly Option[]): Option[] =>
			pinnedFirst(options, pinnedFilterTypes(wall))
	};
}
