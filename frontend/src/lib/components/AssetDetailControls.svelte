<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import Heart from '$lib/components/common/Heart.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import RatingChip from '$lib/components/common/RatingChip.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { judge, tally, type Subject } from '$lib/library/judgement.svelte';
	import { GREYED } from '$lib/tips/greyed';

	type Props = Subject & { oCount?: number };

	let { id, favorite, rating, oCount = 0 }: Props = $props();

	const judged = judge(() => ({ id, favorite, rating }));

	const counted = tally(() => ({ id, o_count: oCount }));
	const counterName = $derived(`O counter: ${counted.count}`);
</script>

<div class="detail-controls">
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
	.detail-controls {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
	}
</style>
