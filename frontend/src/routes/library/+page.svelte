<script lang="ts">
	import { untrack } from 'svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { hiddenPress, vault } from '$lib/shell/vault.svelte';
	import { session } from '$lib/shell/session.svelte';
	import DestinationList from '$lib/components/shell/DestinationList.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { LIBRARY_ROWS, libraryRows } from '$lib/components/shell/nav';
	import { rail } from '$lib/components/shell/rail-state.svelte';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { LibraryCounts } from '$lib/library/library-counts.svelte';
	import RecentStrip from '$lib/library/RecentStrip.svelte';
	import { bandsOf, counting } from '$lib/organize/bands';
	import { answered, heldBoard } from '$lib/organize/organize.svelte';

	const counts = new LibraryCounts();
	const readBoard = () => {
		if (phoneWidth.yes && session.isAdmin) void heldBoard.refresh().catch(() => {});
	};
	const count = () => (phoneWidth.yes ? counts.load() : Promise.resolve());
	reloadOnLibraryChange(() => {
		readBoard();
		return count();
	});
	$effect(() => {
		void answered.stamp;
		void phoneWidth.yes;
		untrack(() => {
			readBoard();
			void count();
		});
	});

	const waiting = $derived.by(() => {
		const cards = bandsOf(heldBoard.found?.queues ?? [])
			.filter((band) => band.heading.name === 'decision')
			.flatMap((band) => band.cards);
		if (heldBoard.found === null || cards.some(counting)) return undefined;
		return cards.reduce((sum, card) => sum + card.count, 0);
	});

	const hidden = $derived(
		phoneWidth.yes && vault.loaded
			? {
					icon: hiddenPress.icon,
					name: hiddenPress.name,
					label: hiddenPress.label,
					pressed: vault.unlocked,
					press: hiddenPress.press
				}
			: undefined
	);

	const rows = $derived(
		phoneWidth.yes
			? libraryRows(rail.order)
					.filter((item) => !item.admin || session.isAdmin)
					.map((item) => ({
						...item,
						count: item.id === 'organize' ? waiting : counts.of[item.id],
						unit: item.id === 'organize' ? 'waiting' : undefined,
						act: item.id === 'hidden' ? hidden : undefined
					}))
			: LIBRARY_ROWS.filter((item) => !item.admin || session.isAdmin)
	);
</script>

<svelte:head><title>Library</title></svelte:head>

<PageFrame measure>
	{#snippet header()}
		<PageHeader title="Library" icon="newsstand" />
	{/snippet}
	{#if phoneWidth.yes}<RecentStrip />{/if}
	<DestinationList items={rows} label="Library" />
</PageFrame>
