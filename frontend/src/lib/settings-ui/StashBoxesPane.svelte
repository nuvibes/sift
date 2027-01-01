<script lang="ts">
	import EnrichmentSection from './Enrichment.svelte';
	import StashBoxesSection from './StashBoxes.svelte';
	import { StashBoxes } from './stash-boxes.svelte';
	import UnlockSecrets from './UnlockSecrets.svelte';
	import PaneLede from './PaneLede.svelte';
	import { COPY } from './StashBoxes.search';

	const boxes = new StashBoxes();
	boxes.follow();
</script>

<PaneLede text={COPY.lede} />

<UnlockSecrets onunlocked={() => void boxes.load()} />

<EnrichmentSection {boxes}>
	{#snippet list()}
		<StashBoxesSection {boxes} />
	{/snippet}
</EnrichmentSection>
