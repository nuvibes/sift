<script lang="ts">
	/* NOT ON THE GALLERY: every group on it reads this install's real swaps and devices. */
	/*
	 * Settings > Swaps: what a swap tells another Sift about this install (the device id and its
	 * reset) and the tunnel a join goes through, then the ways to the lists that are on the Swaps
	 * page. Admins only, as every swap setting is.
	 */
	import { goto } from '$app/navigation';
	import { sectionHref, SWAPS_SECTION } from '$lib/swap/swaps-page';
	import ActionRow from './ActionRow.svelte';
	import DeviceId from './DeviceId.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SwapTunnels from './SwapTunnels.svelte';
	import PaneLede from './PaneLede.svelte';
	import { COPY } from './Swaps.search';
</script>

<PaneLede text={COPY.lede} />
<DeviceId />
<SwapTunnels />
<SettingGroup id="swaps.page" heading={COPY.page.heading} help={COPY.page.help}>
	<ActionRow
		id="swaps.partners"
		label={COPY.partners.heading}
		action={COPY.page.open}
		actionLabel={COPY.page.partners}
		onclick={() => void goto(sectionHref(SWAPS_SECTION.devices))}
	/>
	<ActionRow
		id="swaps.past"
		label={COPY.past.heading}
		action={COPY.page.open}
		actionLabel={COPY.page.past}
		onclick={() => void goto(sectionHref(SWAPS_SECTION.past))}
	/>
</SettingGroup>
