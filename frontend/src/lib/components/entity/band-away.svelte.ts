import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { rememberedFlag } from '$lib/shell/remembered.svelte';

export function bandAway(kind: string): { on: boolean } {
	return phoneWidth.yes
		? rememberedFlag(`sift.entity.phone.${kind}`, true)
		: rememberedFlag(`sift.entity.compact.${kind}`, false);
}
