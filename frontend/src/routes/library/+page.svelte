<script lang="ts">
	/* Library: every kind of thing the files are grouped into, one row each with how many. */
	import { untrack } from 'svelte';
	import { session } from '$lib/shell/session.svelte';
	import DestinationList from '$lib/components/shell/DestinationList.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { LIBRARY_ROWS } from '$lib/components/shell/nav';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { LibraryCounts } from '$lib/library/library-counts.svelte';

	const counts = new LibraryCounts();
	untrack(() => void counts.load());
	reloadOnLibraryChange(() => counts.load());

	/* A guest is shown the rows a guest can open, for the rail's reason. */
	const rows = $derived(
		LIBRARY_ROWS.filter((item) => !item.admin || session.isAdmin).map((item) => ({
			...item,
			count: counts.of[item.id]
		}))
	);
</script>

<svelte:head><title>Library</title></svelte:head>

<PageFrame measure>
	{#snippet header()}
		<PageHeader title="Library" icon="newsstand" />
	{/snippet}
	<DestinationList items={rows} label="Library" />
</PageFrame>
