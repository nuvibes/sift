<script lang="ts">
	/* NOT ON THE GALLERY: every group on it reads this install's real swaps and devices. */
	/*
	 * Settings > Swaps: what a swap tells another Sift about this install (the device id and its
	 * reset), the devices met, the tunnel a join goes through, then the swaps that have ended, each
	 * with its receipt and its Undo. Admins only, as every swap route is.
	 */
	import DeviceId from './DeviceId.svelte';
	import PastSwaps from './PastSwaps.svelte';
	import SwapPartners from './SwapPartners.svelte';
	import SwapTunnels from './SwapTunnels.svelte';
	import PaneLede from './PaneLede.svelte';
	import { COPY } from './Swaps.search';
</script>

<PaneLede text={COPY.lede} />
<DeviceId />
<SwapPartners />
<SwapTunnels />
<!-- Last: a reading, not a choice, and the newest few are shown until the rest are asked for. -->
<PastSwaps />
