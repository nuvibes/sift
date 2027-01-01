<script lang="ts">
	import BandRelayHarness from './BandRelayHarness.svelte';
	import EntityHeader from './EntityHeader.svelte';

	interface Props {
		name?: string;
		coverAssetId?: string | null;
		coverUploadId?: string | null;
		coverHref?: string;
		counts?: string;
	}

	let {
		name = 'Somebody',
		coverAssetId = null,
		coverUploadId = null,
		coverHref,
		counts
	}: Props = $props();
</script>

{#snippet identity()}
	<EntityHeader {name} {coverAssetId} {coverUploadId} {coverHref} {counts} />
{/snippet}

<BandRelayHarness above={identity} />
