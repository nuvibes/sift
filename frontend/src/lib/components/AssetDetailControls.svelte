<script lang="ts">
	/* The heart, the stars and the O counter in the detail view, on the tile's own components. */
	import {
		Button,
		ContextMenu,
		ContextMenuGroup,
		ContextMenuItem,
		Heart,
		MenuButton,
		RatingChip
	} from '$lib/components/common';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { judge, tally, type Subject } from '$lib/library/judgement.svelte';
	import { GREYED } from '$lib/tips/greyed';

	/* `Subject` plus the tally, which is written as an ACT (`tally`). */
	type Props = Subject & { oCount?: number };

	let { id, favorite, rating, oCount = 0 }: Props = $props();

	/* The one state behind every heart and star. */
	const judged = judge(() => ({ id, favorite, rating }));

	const counted = tally(() => ({ id, o_count: oCount }));
	/* The name says what the figure IS, or a screen reader hears a bare "0". */
	const counterName = $derived(`O counter: ${counted.count}`);
</script>

<div class="detail-controls">
	<!-- A phone's bar has no tooltips, so each mark there wears its word. -->
	<Heart
		favorite={judged.favorite}
		onchange={judged.setFavorite}
		size={20}
		words={phoneWidth.yes ? 'Favorite' : undefined}
	/>
	<RatingChip
		rating={judged.rating}
		onchange={judged.setRating}
		size={20}
		label="This file"
		words={phoneWidth.yes ? 'Rate' : undefined}
	/>
	<!--
	The O counter: a quiet `Button` with a glyph and a number, drawn at nought too, pressed as the
	heart is (`mark-press`). A press is one more; the right-click menu (a sheet on a phone) holds the rest.
	-->
	{#snippet oCounterRows()}
		<ContextMenuGroup>
			<ContextMenuItem label="One more" icon="water_drop" filled onselect={counted.more} />
			<ContextMenuItem
				label="One fewer"
				icon="do_not_disturb_on"
				disabled={counted.count === 0}
				why={counted.count === 0 ? GREYED.counterAtZero : ''}
				onselect={counted.less}
			/>
		</ContextMenuGroup>
		<ContextMenuGroup>
			<ContextMenuItem
				label="Reset the O counter"
				icon="restore_from_trash"
				disabled={counted.count === 0}
				why={counted.count === 0 ? GREYED.counterAtZero : ''}
				onselect={counted.clear}
			/>
		</ContextMenuGroup>
	{/snippet}
	{#if phoneWidth.yes}
		<MenuButton label="O counter">
			{#snippet trigger({ props })}
				<Button
					{...props}
					tone="quiet"
					class="mark-press"
					icon="water_drop"
					iconFilled={counted.count > 0}
					iconSize={20}
					aria-label={counterName}
				>
					{counted.count}
				</Button>
			{/snippet}
			{@render oCounterRows()}
		</MenuButton>
	{:else}
		<ContextMenu label="O counter" triggerClass="o-counter">
			<Button
				tone="quiet"
				class="mark-press"
				icon="water_drop"
				iconFilled={counted.count > 0}
				iconSize={20}
				aria-label={counterName}
				onclick={counted.more}
			>
				{counted.count}
			</Button>

			{#snippet items()}
				{@render oCounterRows()}
			{/snippet}
		</ContextMenu>
	{/if}
</div>

<style>
	/* No spacing of its own: the action row owns the gaps. */
	.detail-controls {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
	}
</style>
