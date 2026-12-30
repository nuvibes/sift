<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';
	import type { Layable } from '$lib/grid/justify';

	export const design = {
		name: 'TileSkeleton',
		category: 'composition',
		role: 'the rows of file tiles a wall is about to draw, in mixed widths',
		basis: 'composes:Skeleton',
		states: ['a wall', 'with a line under each tile']
	} satisfies DesignEntry;

	/** Widths over heights a library mixes; fixed, so a second look is the same wall. */
	const SHAPES = [16 / 9, 2 / 3, 4 / 3, 16 / 9, 2 / 3, 16 / 9, 2 / 3, 4 / 3, 1, 16 / 9, 3 / 4];

	function shapes(count: number): Layable[] {
		return Array.from({ length: count }, (_, at) => ({
			id: String(at),
			width: SHAPES[at % SHAPES.length] * 1000,
			height: 1000
		}));
	}
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no skeleton in it, and nothing here is pressed. */

	/* Laid out by the wall's own `justify`, so rows, gaps and both edges are where the files' are;
	 * each row's exact height is its files', known only once they are here. */
	import { GRID_GUTTER, itemsToFill, justify, targetRowHeight } from '$lib/grid/justify';
	import { gridSize } from '$lib/grid/grid.svelte';

	import Skeleton from './Skeleton.svelte';
	import { rowsToFill } from './to-fill';

	interface Props {
		/** The wall's row height; the size control's own where the wall is not here yet. */
		rowHeight?: number;
		gutter?: number;
		/** The line kept under every tile, on a wall whose rows carry a name. */
		caption?: number;
	}

	let { rowHeight, gutter = GRID_GUTTER, caption = 0 }: Props = $props();

	let across = $state(0);
	const target = $derived(rowHeight ?? targetRowHeight(gridSize.step, across));
	const rows = $derived.by(() => {
		if (across <= 0) return [];
		const wanted = rowsToFill(target + caption + gutter) + 1;
		const items = shapes(itemsToFill(wanted, { containerWidth: across, rowHeight: target }));
		return justify(items, { containerWidth: across, targetHeight: target, gutter }).filter(
			(row) => row.filled
		);
	});
</script>

<div
	class="tiles"
	style:--tiles-gap="{gutter}px"
	style:--tiles-caption="{caption}px"
	aria-hidden="true"
	bind:clientWidth={across}
>
	{#each rows as row, at (at)}
		<div class="row" style:height="{row.height}px">
			{#each row.tiles as tile (tile.id)}
				<div class="tile" style:width="{tile.width}px"><Skeleton shape="block" fill /></div>
			{/each}
		</div>
	{/each}
</div>

<style>
	/* The room over a wall's first row, where a tile rises under the pointer. */
	.tiles {
		padding-block-start: var(--space-2);
	}

	.row {
		display: flex;
		gap: var(--tiles-gap);
		margin-block-end: calc(var(--tiles-gap) + var(--tiles-caption));
	}

	.tile {
		flex: none;
		border-radius: var(--tile-radius);
	}
</style>
