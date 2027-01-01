<script lang="ts">
	import type { Snippet } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import Heart from '$lib/components/common/Heart.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import PickMenu from '$lib/components/common/PickMenu.svelte';
	import RatingChip from '$lib/components/common/RatingChip.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
	import TagChip from '$lib/components/common/TagChip.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import EnrichmentMarks from '$lib/components/entity/EnrichmentMarks.svelte';
	import { madeByGlyph, madeBySaid, type Maker } from '$lib/entity/enrich.svelte';
	import { tags as tagStore } from '$lib/entity/tags.svelte';
	import { PICK_PAGE } from '$lib/search/frequent.svelte';
	import type { PickChoice, PickPage } from '$lib/components/common/verbs';
	import { pickRow } from '$lib/entity/entity-picture';
	import type { components } from '$lib/api/schema';

	interface Props {
		name: string;
		summary?: Snippet;
		counts: string;
		oCount: number | null;
		favorite: boolean;
		rating: number | null;
		onfavorite?: (favorite: boolean) => void;
		onrate?: (rating: number | null) => void;
		enrichedBy: readonly { name: string; box: string | null }[];
		madeBy: Maker | null;
		tags: components['schemas']['TagOnEntity'][];
		onuntag?: (tagId: string) => void;
		ontag?: (tag: PickChoice) => void | Promise<void>;
		editing: boolean;
		brief?: boolean;
	}

	let {
		name,
		summary,
		counts,
		oCount,
		favorite,
		rating,
		onfavorite,
		onrate,
		enrichedBy,
		madeBy,
		tags,
		onuntag,
		ontag,
		editing,
		brief = false
	}: Props = $props();

	const tallied = $derived(
		typeof oCount === 'number' && Number.isFinite(oCount) ? Math.max(0, Math.round(oCount)) : 0
	);

	async function askTags(typed: string): Promise<PickPage> {
		const asked = await tagStore.choices(typed, PICK_PAGE);
		const on = new Set(tags.map((chip) => chip.id));
		const rows = asked.items.filter((tag) => !on.has(tag.id));
		return {
			choices: rows.map((tag) => pickRow('tag', tag)),
			more: Math.max(0, asked.total - asked.items.length)
		};
	}

	async function makeTag(named: string): Promise<PickChoice> {
		const made = await tagStore.create(named);
		return { id: made.id, name: made.name };
	}
</script>

<div class="about" class:brief>
	<Scroller>
		<div class="about-inner">
			{#if !brief}{@render summary?.()}{/if}

			{#if counts || tallied > 0}
				<p class="counts">
					{counts}
					{#if tallied > 0}
						<Tooltip label="O counter: {tallied}">
							<span class="o-tally">
								<Icon name="water_drop" size={16} filled />
								<span>{tallied}</span>
							</span>
						</Tooltip>
					{/if}
				</p>
			{/if}

			{#if onfavorite || onrate || enrichedBy.length > 0}
				<div class="opinions">
					{#if onfavorite || onrate}
						<Heart {favorite} onchange={(next) => onfavorite?.(next)} size={20} />
						<RatingChip {rating} onchange={(next) => onrate?.(next)} size={20} label={name} />
					{/if}
					<EnrichmentMarks
						padded
						onPage
						sources={enrichedBy.map((one) => ({
							via: 'stash',
							name: one.name,
							box: one.box
						}))}
					/>
				</div>
			{/if}

			{#if madeBy && !brief}
				<p class="made-by">
					{#if madeBy.box_name}
						<EnrichmentMarks
							onPage
							said="created"
							sources={[{ via: 'stash', name: madeBy.box_name, box: madeBy.box_slug }]}
						/>
					{:else if madeBy.via && madeByGlyph(madeBy)}
						<EnrichmentMarks
							onPage
							said="created"
							sources={[{ via: madeBy.via, act: madeBy.act, name: null, box: null }]}
						/>
					{/if}
					<span>{madeBySaid(madeBy)}</span>
				</p>
			{/if}

			{#if !brief && (ontag || tags.length > 0)}
				<div class="tags">
					{#each tags as chip (chip.id)}
						<TagChip
							name={chip.name}
							onremove={onuntag && !editing ? () => void onuntag?.(chip.id) : undefined}
						/>
					{/each}

					{#if ontag && !editing}
						<MenuButton label="Add a Tag to {name}" scrolls={false}>
							{#snippet trigger({ props })}
								<Chip tone="outline" icon="add" trigger={props}>Add Tag</Chip>
							{/snippet}
							<PickMenu
								label="Tag"
								icon="shoppingmode"
								kind="tag"
								plural="Tags"
								inline
								ask={askTags}
								onpick={(choice) => void ontag?.(choice)}
								oncreate={makeTag}
							/>
						</MenuButton>
					{/if}
				</div>
			{/if}
		</div>
	</Scroller>
</div>

<style>
	.about {
		align-self: start;
		grid-area: about;
		min-width: 0;
		/* quirk: A scroller in a box with only a max height lays out at its content's full height and spills out */
		max-block-size: calc(var(--entity-cover-width) * 4 / 3);
		min-block-size: 0;
		display: grid;
		grid-template-rows: minmax(0, 1fr);
	}

	.about-inner {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		min-width: 0;
	}

	.counts {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-3);
		margin: 0;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.o-tally {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
	}

	.made-by {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		margin: 0;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.opinions {
		display: flex;
		align-items: center;
		gap: var(--space-1);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.opinions {
			gap: var(--space-2);
		}
	}

	.tags {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.about {
			max-block-size: none;
		}

		.brief .about-inner {
			flex-flow: row wrap;
			align-items: center;
			column-gap: var(--space-3);
			row-gap: 0;
			min-block-size: var(--touch-target);
		}

		.brief .opinions {
			min-block-size: var(--touch-target);
		}

		.about.brief {
			margin-block-end: calc(-1 * var(--space-3));
		}
	}
</style>
