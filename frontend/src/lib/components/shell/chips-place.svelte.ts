import { untrack } from 'svelte';
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { rememberedFlag } from '$lib/shell/remembered.svelte';

interface Now {
	anything: boolean;
	panelOpen: boolean;
	reachable: boolean;
	besides: boolean;
}

export type ChipsPlace = 'nowhere' | 'bar' | 'panel';

export function chipsPlace(now: () => Now) {
	const pin = rememberedFlag('sift.filters.bar.pinned', false);
	let pinnedAsItOpened = $state(untrack(() => pin.on && now().anything));
	$effect(() => {
		const { anything, panelOpen, reachable } = now();
		if ((!panelOpen && reachable) || !anything) pinnedAsItOpened = pin.on && anything;
	});
	const at = $derived.by((): ChipsPlace => {
		const { anything, panelOpen, reachable, besides } = now();
		if (!anything) return 'nowhere';
		if (phoneWidth.yes || !reachable) return 'bar';
		if (panelOpen) return besides || pinnedAsItOpened ? 'bar' : 'panel';
		return pin.on ? 'bar' : 'nowhere';
	});
	return {
		pin,
		get at() {
			return at;
		}
	};
}
