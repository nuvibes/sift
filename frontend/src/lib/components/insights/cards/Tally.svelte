<script lang="ts">
	/*
	 * A card's figures side by side, each its number over its label: what a band's tile counts
	 * beside its lead figure. A figure of nothing is left out, as everywhere on Insights.
	 */
	import type { components } from '$lib/api/schema';
	import { saidOf, worthACard } from '$lib/components/insights/figures';

	type Figure = components['schemas']['Figure'];

	interface Props {
		figures: readonly Figure[];
	}

	let { figures }: Props = $props();

	const shown = $derived(figures.filter(worthACard).slice(0, 4));
</script>

{#if shown.length > 0}
	<dl class="tally">
		{#each shown as figure (figure.label)}
			<div class="one">
				<dt>{figure.label}</dt>
				<dd>{saidOf(figure.said, figure.value, figure.unit)}</dd>
			</div>
		{/each}
	</dl>
{/if}

<style>
	/* Side by side while every number fits whole; a figure that would be cut takes a row of its
	   own instead ("about 357,000" beside two more in a tile's half). */
	.tally {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2) var(--space-3);
		margin: 0;
	}

	/* Packed to the top, so numbers stay level beside a label that took a second line. */
	.one {
		display: flex;
		flex: 1 1 0;
		flex-direction: column-reverse;
		justify-content: flex-end;
		gap: var(--space-1);
		min-inline-size: min-content;
		padding-inline-start: var(--space-2);
		border-inline-start: 2px solid var(--sift-accent-tint-2);
	}

	/* A label takes three lines before it is cut: three figures share a tile's half. */
	dt {
		display: -webkit-box;
		overflow: hidden;
		font: var(--text-micro);
		letter-spacing: var(--tracking-micro);
		text-transform: uppercase;
		color: var(--sift-ink-2);
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 3;
		line-clamp: 3;
	}

	dd {
		margin: 0;
		font: var(--text-h2);
		color: var(--sift-ink);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
</style>
