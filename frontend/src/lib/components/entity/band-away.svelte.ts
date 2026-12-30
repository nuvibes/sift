/* Whether a detail page's band (picture and facts) is put away, remembered per kind; the header and
 * the placeholder that stands for it read the one answer. */
import { phoneWidth } from '$lib/components/common/phone-width.svelte';
import { rememberedFlag } from '$lib/shell/remembered.svelte';

/** Away by default on a phone, open by default on a desk. */
export function bandAway(kind: string): { on: boolean } {
	return phoneWidth.yes
		? rememberedFlag(`sift.entity.phone.${kind}`, true)
		: rememberedFlag(`sift.entity.compact.${kind}`, false);
}
