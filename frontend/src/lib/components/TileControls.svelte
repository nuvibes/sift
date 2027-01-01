<script lang="ts">
	import Heart from '$lib/components/common/Heart.svelte';
	import { judge, type Judgement, type Subject } from '$lib/library/judgement.svelte';
	import { onAssetStateChange } from '$lib/library/changes.svelte';
	import { ratingScale } from '$lib/library/rating.svelte';
	import { FAVORITE_MARK, RATING_MARK, tileMarks } from '$lib/grid/tile-marks.svelte';

	type Props = Subject & {
		onchange?: (state: Judgement) => void;
	};

	let { id, favorite, rating, onchange }: Props = $props();

	const judged = judge(() => ({ id, favorite, rating }));

	onAssetStateChange((state) => {
		if (state.asset_id === id) onchange?.({ favorite: state.favorite, rating: state.rating });
	});

	const stars = $derived(ratingScale.shown(judged.rating));
	const outOf = $derived(ratingScale.stars);

	const showsHeart = $derived(tileMarks.shows(FAVORITE_MARK));
	const showsScore = $derived(tileMarks.shows(RATING_MARK));

	const BOTTOM_ROW = [FAVORITE_MARK, RATING_MARK] as const;
</script>

{#snippet heartMark()}
	{#if showsHeart}
		<span class={tileMarks.revealed(FAVORITE_MARK)}>
			<Heart favorite={judged.favorite} onchange={judged.setFavorite} size={16} />
		</span>
	{/if}
{/snippet}

{#snippet ratingMark()}
	{#if stars && showsScore}
		<span
			class="rating tile-badge {tileMarks.revealed(RATING_MARK)}"
			aria-label="Rated {stars} out of {outOf}"
		>
			{stars}&#9733;
		</span>
	{/if}
{/snippet}

<span class="controls-row">
	{#each tileMarks.restingFirst(BOTTOM_ROW) as key (key)}
		{@const draw = { [FAVORITE_MARK]: heartMark, [RATING_MARK]: ratingMark }[key]}
		{@render draw()}
	{/each}
</span>

<style>
	.controls-row {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		width: 100%;
	}

	.controls-row :global(button) {
		padding: 0;
	}

	.rating {
		padding-block-start: var(--tile-chip-ink);
		white-space: nowrap;
	}

	@container (max-height: 150px) {
		.controls-row :global(button),
		.rating {
			display: none;
		}
	}
</style>
