<script lang="ts">
	import MediaStage from './MediaStage.svelte';
	import PlayerBarMenuProbe from './PlayerBarMenuProbe.test.svelte';
</script>

<MediaStage>
	{#snippet media()}
		<PlayerBarMenuProbe onhold={() => {}} onrelease={() => {}} />
	{/snippet}
</MediaStage>
