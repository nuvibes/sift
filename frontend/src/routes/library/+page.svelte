<script lang="ts">
	/* Library: the last files opened, then every kind of thing the files are grouped into, one row
	 * each with how many, in the order this account gave its rail. */
	import { untrack } from 'svelte';
	import { session } from '$lib/shell/session.svelte';
	import DestinationList from '$lib/components/shell/DestinationList.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { libraryRows } from '$lib/components/shell/nav';
	import { rail } from '$lib/components/shell/rail-state.svelte';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { LibraryCounts } from '$lib/library/library-counts.svelte';
	import RecentStrip from '$lib/library/RecentStrip.svelte';
	import { bandsOf, counting } from '$lib/organize/bands';
	import { answered, heldBoard } from '$lib/organize/organize.svelte';

	const counts = new LibraryCounts();
	/* Organize's board is an admin's, and the server refuses anybody else. */
	const readBoard = () => {
		if (session.isAdmin) void heldBoard.refresh().catch(() => {});
	};
	untrack(() => void counts.load());
	reloadOnLibraryChange(() => {
		readBoard();
		return counts.load();
	});
	$effect(() => {
		void answered.stamp;
		untrack(readBoard);
	});

	/* What needs an answer; nothing is said until every pile of it is counted. */
	const waiting = $derived.by(() => {
		const cards = bandsOf(heldBoard.found?.queues ?? [])
			.filter((band) => band.heading.name === 'decision')
			.flatMap((band) => band.cards);
		if (heldBoard.found === null || cards.some(counting)) return undefined;
		return cards.reduce((sum, card) => sum + card.count, 0);
	});

	/* A guest is shown the rows a guest can open, for the rail's reason. */
	const rows = $derived(
		libraryRows(rail.order)
			.filter((item) => !item.admin || session.isAdmin)
			.map((item) =>
				item.id === 'organize'
					? { ...item, count: waiting, unit: 'waiting' }
					: { ...item, count: counts.of[item.id] }
			)
	);
</script>

<svelte:head><title>Library</title></svelte:head>

<PageFrame measure>
	{#snippet header()}
		<PageHeader title="Library" icon="newsstand" />
	{/snippet}
	<RecentStrip />
	<DestinationList items={rows} label="Library" />
</PageFrame>
