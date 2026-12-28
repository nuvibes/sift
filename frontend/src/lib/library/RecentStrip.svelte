<script lang="ts">
	/* NOT ON THE GALLERY: it is the head of the phone's Library screen, a row of `DestinationList` over
	   the shared `Tile`s, and both are drawn there. */

	/* The last few files this account opened, over Library's rows; its head opens the whole list. */
	import { untrack } from 'svelte';
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import DestinationList from '$lib/components/shell/DestinationList.svelte';
	import { navItem } from '$lib/components/shell/nav';
	import Tile from '$lib/components/Tile.svelte';
	import { asNeighbour } from '$lib/components/wall-run';
	import { fileArriving, stillMissing } from '$lib/components/wall-media.svelte';
	import { thumbUrl } from '$lib/entity/art';
	import type { GridItem } from '$lib/grid/grid.svelte';
	import {
		onAssetStateChange,
		onFilesGone,
		reloadOnLibraryChange
	} from '$lib/library/changes.svelte';
	import { openAsset } from '$lib/player/asset-view';

	const HOW_MANY = 12;
	const HEIGHT = 96;

	const head = [navItem('recent')].filter((item) => item !== undefined);

	let files = $state<GridItem[]>([]);
	let round = 0;

	async function load(): Promise<void> {
		const mine = ++round;
		try {
			const answer = await api.get<components['schemas']['AssetPageResponse']>('/assets', {
				query: { viewed: 'yes', sort: 'viewed', limit: HOW_MANY, counted: 'false' }
			});
			if (mine === round) files = answer.items;
		} catch {
			// The head still opens the list, which says what went wrong.
		}
	}

	untrack(() => void load());
	reloadOnLibraryChange(() => load());
	/* A file opened over this screen is now the newest. */
	onAssetStateChange(() => void load());
	onFilesGone((ids) => (files = files.filter((file) => !ids.includes(file.id))));

	/* As wide as its picture, within a strip that still shows the next one. */
	function widthOf(item: GridItem): number {
		if (!item.width || !item.height) return HEIGHT;
		return Math.round(Math.min(2, Math.max(0.5, item.width / item.height)) * HEIGHT);
	}
</script>

<section class="recent" aria-label="Recently viewed">
	<DestinationList items={head} label="Recently viewed" />
	{#if files.length > 0}
		<Scroller horizontal>
			<div class="strip">
				{#each files as item (item.id)}
					<Tile
						{item}
						width={widthOf(item)}
						height={HEIGHT}
						thumbSrc={item.concealed || !item.thumb ? undefined : thumbUrl(item)}
						importing={fileArriving(item)}
						placeholder={stillMissing(item)}
						reason={item.verdict ?? undefined}
						onopen={item.concealed ? undefined : (id) => openAsset(id, files.map(asNeighbour))}
					/>
				{/each}
			</div>
		</Scroller>
	{/if}
</section>

<style>
	.recent {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
		margin-block-end: var(--space-4);
	}

	.strip {
		display: flex;
		gap: var(--space-2);
	}
</style>
