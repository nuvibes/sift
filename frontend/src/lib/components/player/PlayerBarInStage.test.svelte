<script lang="ts">
	/* The bar with a menu in its drawer, drawn on a stage, as the application draws it. */
	import MediaStage from './MediaStage.svelte';
	import PlayerBarMenuProbe from './PlayerBarMenuProbe.test.svelte';
</script>

<MediaStage>
	{#snippet media()}
		<PlayerBarMenuProbe onhold={() => {}} onrelease={() => {}} />
	{/snippet}
</MediaStage>
