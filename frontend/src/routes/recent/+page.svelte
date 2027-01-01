<script lang="ts">
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import { untrack } from 'svelte';
	import { page } from '$app/state';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { WallWords, emptyWallSays, wordsIn } from '$lib/components/shell/wall-words';

	const QUERY = { viewed: 'yes' };

	let term = $state(wordsIn(page.url));
	const words = new WallWords();
	const typedHere = $derived(wordsIn(page.url));
	$effect(() => {
		const arrived = typedHere;
		untrack(() => {
			if (words.echoed(arrived)) return;
			term = arrived;
		});
	});
</script>

<svelte:head><title>Recently viewed</title></svelte:head>

<AssetGrid
	query={QUERY}
	fixedSort="viewed"
	icon="history"
	title="Recently viewed"
	empty={emptyWallSays('recently viewed files', typedHere, false, 'No recently viewed files yet.')}
>
	{#snippet tools()}
		<WallControls
			noun="file"
			plural="recently viewed"
			bind:term
			onsettled={(typed) => words.write(page.url, typed)}
		/>
	{/snippet}
</AssetGrid>
