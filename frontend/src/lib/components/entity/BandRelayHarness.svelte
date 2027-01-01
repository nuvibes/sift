<script lang="ts">
	import type { Snippet } from 'svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageAbove from '$lib/components/shell/PageAbove.svelte';

	interface Props {
		above: Snippet;
	}

	let { above }: Props = $props();
</script>

<PageFrame>
	{#snippet header()}
		<PageAbove>{@render above()}</PageAbove>
	{/snippet}
	{#snippet children()}
		<p>The files, on a real page.</p>
	{/snippet}
</PageFrame>
