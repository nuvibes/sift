<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'RatingChoices',
		category: 'control',
		role: 'the stars or the number a rating is picked from',
		basis: 'bits-ui:ContextMenu',
		states: ['stars', 'number']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import { ContextMenu } from 'bits-ui';
	import Separator from './Separator.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { ratingScale, starred } from '$lib/library/rating.svelte';

	interface Props {
		rating: number | null;
		onpick: (rating: number | null) => void;
		menu?: boolean;
	}

	let { rating, onpick, menu = false }: Props = $props();

	const outOf = $derived(ratingScale.stars);
	const STARS = $derived(Array.from({ length: outOf }, (_, index) => outOf - index));

	const set = $derived(ratingScale.shown(rating));

	const chosen = $derived(set === null ? 'none' : String(set));
</script>

{#snippet face(value: number)}
	<span class="row" aria-hidden="true">
		<Icon name="star" size={16} filled={set !== null && value <= set} />
		<span class="count">{value}</span>
	</span>
{/snippet}

{#snippet menuRows()}
	{#each STARS as value (value)}
		<ContextMenu.RadioItem value={String(value)} textValue={starred(value)}>
			{#snippet child({ props })}
				<button
					{...props}
					type="button"
					class="choice"
					class:current={value === set}
					aria-label={starred(value)}
				>
					{@render face(value)}
				</button>
			{/snippet}
		</ContextMenu.RadioItem>
	{/each}

	{#if rating !== null}
		<Separator />
		<ContextMenu.Item onSelect={() => onpick(null)} textValue="No rating">
			{#snippet child({ props })}
				<button {...props} type="button" class="choice"> No rating </button>
			{/snippet}
		</ContextMenu.Item>
	{/if}
{/snippet}

{#if menu}
	<ContextMenu.RadioGroup
		value={chosen}
		onValueChange={(next: string) => onpick(ratingScale.stored(Number(next)))}
	>
		{#snippet child({ props })}
			<div {...props} class="choices">
				{@render menuRows()}
			</div>
		{/snippet}
	</ContextMenu.RadioGroup>
{:else}
	<div class="choices" role="group" aria-label="Rating">
		{#each STARS as value (value)}
			<button
				type="button"
				class="choice"
				class:current={value === set}
				aria-label={starred(value)}
				aria-pressed={value === set}
				onclick={() => onpick(ratingScale.stored(value))}
			>
				{@render face(value)}
			</button>
		{/each}

		{#if rating !== null}
			<Separator />
			<button type="button" class="choice" onclick={() => onpick(null)}> No rating </button>
		{/if}
	</div>
{/if}

<style>
	.choices {
		display: flex;
		flex-direction: column;
	}

	.choices :global(.separator) {
		margin-block: var(--space-1);
	}

	.choice {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		padding: var(--menu-row-padding);
		border: 0;
		border-radius: var(--menu-row-radius);
		background: transparent;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
		text-align: start;
		cursor: pointer;
	}

	.choice {
		transition:
			background var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.choice {
			min-block-size: var(--touch-target);
			user-select: none;
		}
	}

	.choice:hover,
	.choice[data-highlighted] {
		background: var(--menu-row-highlight);
		color: var(--sift-ink);
	}

	.choice:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.choice.current {
		color: var(--sift-star);
	}

	.row {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
	}

	.count {
		font-variant-numeric: tabular-nums;
	}
</style>
