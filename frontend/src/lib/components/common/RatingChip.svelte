<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'RatingChip',
		category: 'primitive',
		role: 'the rating drawn as the star beside the heart, and the chooser it opens',
		basis: 'composes:RatingChoices,Popover',
		states: ['unrated', 'hover', 'rated', 'read-only']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: the mark and the chooser are Sift's own: a button with a glyph in it, and `RatingChoices`; the popover that opens the chooser is bits-ui's. */

	import Popover from '$lib/components/common/Popover.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import RatingChoices from './RatingChoices.svelte';
	import { ratingScale } from '$lib/library/rating.svelte';

	interface Props {
		rating: number | null;
		onchange?: (rating: number | null) => void;
		readonly?: boolean;
		grounded?: boolean;
		label?: string;
		size?: 16 | 18 | 20;
		words?: string;
	}

	let {
		rating,
		onchange,
		readonly = false,
		size = 18,
		label = 'Rating',
		grounded = false,
		words
	}: Props = $props();

	let open = $state(false);

	const shown = $derived(ratingScale.shown(rating));
	const outOf = $derived(ratingScale.stars);

	const said = $derived(
		shown === null ? `${label}: not rated` : `${label}: ${shown} out of ${outOf}`
	);
</script>

{#snippet face(props: Record<string, unknown> = {})}
	<button
		{...props}
		type="button"
		class="mark"
		class:rated={shown !== null}
		class:grounded
		disabled={readonly}
		aria-label={said}
	>
		{#if words}
			<span class="glyphs">{@render glyphs()}</span>
			<span class="words">{words}</span>
		{:else}
			{@render glyphs()}
		{/if}
	</button>
{/snippet}

{#snippet glyphs()}
	{#if shown !== null}<span class="figure">{shown}</span>{/if}
	<span class="star"><Icon name="star" {size} filled={shown !== null} /></span>
{/snippet}

{#if readonly}
	{@render face()}
{:else}
	<Popover
		bind:open
		label="Rating"
		side="bottom"
		align="start"
		sideOffset={6}
		shape="menu"
		width="auto"
	>
		{#snippet trigger({ props })}
			<span>{@render face(props)}</span>
		{/snippet}
		<RatingChoices
			{rating}
			onpick={(value) => {
				open = false;
				onchange?.(value);
			}}
		/>
	</Popover>
{/if}

<style>
	.glyphs {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
	}

	.words {
		color: var(--sift-ink);
	}

	.mark {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		padding: var(--space-1) var(--space-2);
		border: 0;
		border-radius: var(--radius-md);
		background: transparent;
		color: var(--sift-ink-2);
		font: var(--text-label);
		line-height: 1;
		cursor: pointer;
		transition:
			transform var(--dur-fast) var(--ease),
			color var(--dur-fast) var(--ease);
	}

	.mark:disabled {
		cursor: default;
	}

	.mark:not(:disabled):hover {
		transform: scale(1.18);
	}

	.mark:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.star {
		display: inline-flex;
		color: inherit;
		transition: color var(--dur-fast) var(--ease);
	}

	.mark:not(:disabled):hover .star,
	.mark.rated .star {
		color: var(--sift-star);
	}

	.figure {
		font-variant-numeric: tabular-nums;
	}

	:global(:root[data-motion='reduce']) .mark,
	:global(:root[data-motion='reduce']) .star {
		transition: none;
	}
	.grounded {
		background: var(--sift-scrim);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		:where(.mark) {
			position: relative;
		}

		.mark::after {
			content: '';
			position: absolute;
			inset-block: min(0px, calc((100% - var(--touch-target)) / 2));
			inset-inline: min(0px, calc((100% - var(--touch-target)) / 2));
		}
	}
</style>
