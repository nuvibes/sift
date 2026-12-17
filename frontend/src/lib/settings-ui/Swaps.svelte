<script lang="ts">
	/* NOT ON THE GALLERY: every group on it reads this install's real swaps and devices. */
	/*
	 * Settings > Swaps: the swaps that have ended, each with its receipt and its Undo, then what a
	 * swap tells another Sift about this install (the device id and its reset) and the devices met.
	 * The tunnels a swap goes through stay with Sites and Tunnels, linked from here. Admins only,
	 * as every swap route is.
	 */
	import { LabelledRow, SettingLink } from '$lib/components/common';
	import DeviceId from './DeviceId.svelte';
	import PastSwaps from './PastSwaps.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SwapPartners from './SwapPartners.svelte';
	import { COPY } from './Swaps.search';
</script>

<PastSwaps />
<DeviceId />
<SwapPartners />
<SettingGroup id="swaps.tunnels" heading={COPY.tunnels.heading} help={COPY.tunnels.help}>
	<LabelledRow label={COPY.tunnels.heading}>
		<SettingLink section="sites" setting="sites.swap_join">{COPY.tunnels.link}</SettingLink>
	</LabelledRow>
</SettingGroup>
