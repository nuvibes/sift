<script lang="ts">
	/* The player's own window in the Sift app (`PopoutWindow`): the shell opens it here, on the file
	   and the second it was handed. Anything else in the address draws nothing.
	   WHY NOT FRAMED: the whole window is the picture, with no page around it. */
	import { page } from '$app/state';
	import PopoutWindow from '$lib/components/player/PopoutWindow.svelte';

	const AN_ID = /^[0-9A-HJKMNP-TV-Z]{26}$/;

	const asset = $derived(page.url.searchParams.get('asset') ?? '');
	const at = $derived(Math.max(Number(page.url.searchParams.get('at')) || 0, 0));
	const paused = $derived(page.url.searchParams.get('paused') === '1');
</script>

{#if AN_ID.test(asset)}
	{#key asset}
		<PopoutWindow {asset} {at} {paused} />
	{/key}
{/if}
