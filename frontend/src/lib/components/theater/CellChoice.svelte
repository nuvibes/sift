<script lang="ts">
	/* NOT ON THE GALLERY: this is a row of the app's own buttons reading Theater's wall, drawn at the head of the shared filter panel. */

	import Button from '$lib/components/common/Button.svelte';
	import { aims } from '$lib/theater/aim';
	import { showing } from '$lib/theater/wall.svelte';

	const wall = $derived(showing.wall);
	const editing = $derived(Math.min(wall?.focused ?? 0, (wall?.cells.length ?? 1) - 1));
</script>

{#if wall && wall.cells.length > 1}
	<div class="which" role="group" aria-label="Which cell this filter is for">
		<span class="says">Filtering</span>
		<Button
			tone={wall.everyCell ? 'primary' : 'ghost'}
			pressed={wall.everyCell}
			{...aims(wall, 'every')}
			onclick={() => wall.focusEvery()}
		>
			All cells
		</Button>
		{#each wall.cells as one, at (one.key)}
			<Button
				tone={at === editing && !wall.everyCell ? 'primary' : 'ghost'}
				pressed={at === editing && !wall.everyCell}
				{...aims(wall, at)}
				onclick={() => wall.chooseByNumber(at)}
			>
				Cell {at + 1}
			</Button>
		{/each}
	</div>
{/if}

<style>
	.which {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
		margin-block-end: var(--space-3);
	}

	.says {
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	.which :global(.btn) {
		font-variant-numeric: tabular-nums;
	}
</style>
