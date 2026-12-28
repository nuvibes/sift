<script lang="ts">
	/* A Collection's files on a phone: the wall every other wall of files is, whose pages are one
	 * scroll. A desk's is the page's own. The Collection's two verbs are handed in as acts. */
	import type { Snippet } from 'svelte';
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import type { Crumb } from '$lib/components/common';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import type { GridItem, WallHandle } from '$lib/grid/grid.svelte';
	import { contentsSource, type Collection } from '$lib/library/collections.svelte';
	import { session } from '$lib/shell/session.svelte';

	interface Props {
		id: string;
		collection: Collection | null;
		crumbs: Crumb[];
		/** Who the page is about, over the wall. */
		identity: Snippet;
		tabs: Snippet;
		/** The wall's own search box. */
		tools: Snippet;
		empty: string;
		oncount: (total: number) => void;
		oncover: (id: string) => void;
		/** Asks before the files leave; `gone` takes their tiles off once they have. */
		onremove: (files: GridItem[], gone: (ids: string[]) => void) => void;
	}

	let { id, collection, crumbs, identity, tabs, tools, empty, oncount, oncover, onremove }: Props =
		$props();

	const isCover = (item: GridItem) => collection?.cover_asset_id === item.id;

	function removing(_rows: string[], grid: WallHandle): Verb[] {
		if (!session.isAdmin) return [];
		return [
			{
				id: 'remove-from-collection',
				label: 'Remove from this Collection',
				icon: 'close',
				run: (ids) =>
					onremove(
						ids.flatMap((one) => grid.row(one) ?? []),
						(gone) => gone.forEach(grid.forget)
					)
			}
		];
	}
</script>

{#key id}
	<AssetGrid
		source={contentsSource(id)}
		query={{}}
		filesQuery={collection ? { collections: collection.name } : undefined}
		title="Files"
		titleLevel={2}
		titleHidden
		icon="box"
		beside={tabs}
		above={identity}
		{crumbs}
		{tools}
		{empty}
		{oncount}
		pinnable
		extraVerbs={removing}
		menuExtra={cover}
	/>
{/key}

{#snippet cover(item: GridItem)}
	{#if session.isAdmin}
		<ContextMenuItem
			label={isCover(item) ? 'This is the cover' : 'Choose as the cover'}
			icon="star"
			disabled={isCover(item)}
			why={isCover(item) ? 'This file is already the cover' : ''}
			onselect={() => oncover(item.id)}
		/>
	{/if}
{/snippet}
