<script lang="ts">
	import MediaStage from './MediaStage.svelte';
	import StageProbe from './StageProbe.svelte';
</script>

<MediaStage>
	{#snippet media()}
		<StageProbe />
	{/snippet}
</MediaStage>
