<script lang="ts">
	/* Downloads is an admin's: a guest who types its address is told so, and the screen, whose
	   every read the server would refuse, is never set up. */
	import type { Snippet } from 'svelte';
	import { Empty } from '$lib/components/common';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { session } from '$lib/shell/session.svelte';

	let { children }: { children: Snippet } = $props();
</script>

{#if session.isAdmin}
	{@render children()}
{:else}
	<PageFrame>
		{#snippet header()}
			<PageHeader title="Downloads" icon="download" />
		{/snippet}
		<Empty scope="page" icon="lock" title="Only an admin can use Downloads">
			Ask your admin to download the file for you.
		</Empty>
	</PageFrame>
{/if}

<svelte:head><title>Downloads</title></svelte:head>
