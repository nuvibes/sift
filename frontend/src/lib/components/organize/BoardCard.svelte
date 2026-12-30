<script lang="ts" module>
	import { counting, type Card } from '$lib/organize/bands';

	/** The one word on every card's button, which opens the pile's page. */
	export const REVIEW = 'Review';

	/** What a card at nought says in place of its stills: the board's own words for the state. */
	export const CAUGHT_UP = 'Nothing to review';

	/** A pile with nothing in it keeps its card and says so where its stills would be. A card still
	 * being counted is never at nought (`counting`). */
	export function settled(card: Card<unknown>): boolean {
		return card.count === 0 && !counting(card as Card<{ pending: boolean; count: number | null }>);
	}
</script>

<script lang="ts">
	/* One card on the Organize board: glyph and name, the pile's purpose, the count, two rows of
	 * stills and one Review button, every card the same shape. The whole card is a press; the way
	 * in is `wayIn(queue)`, and null opens nothing. */
	import { goto } from '$app/navigation';
	import { SvelteSet } from 'svelte/reactivity';

	import { Button, SectionHeading, Skeleton } from '$lib/components/common';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import Thumb from '$lib/components/organize/Thumb.svelte';
	import { counted as figureOf } from '$lib/entity/entity-counts';
	import type { IconName } from '$lib/design/icons';
	import { titleOf } from '$lib/organize/bands';
	import { drawnOnAPhone, ON_A_WIDER_WINDOW, wayIn } from '$lib/organize/panels';
	import type { Queue } from '$lib/organize/organize.svelte';

	/* Six across, two rows, each a sixth of the card; a still that cannot be drawn is skipped. */
	const STRIP_ACROSS = 6;
	const STRIP_ROWS = 2;

	/* The purpose is the server's; with none, the two lines stay empty. */
	let { card }: { card: Card<Queue> } = $props();

	const queue = $derived(card.lead);
	const title = $derived(titleOf(card));
	/* On a phone, the first of its piles drawn there: a contact sheet's page only refuses. */
	const opened = $derived(phoneWidth.yes ? drawnOnAPhone(card.queues) : queue);
	const opens = $derived(opened ? wayIn(opened) : null);
	const purpose = $derived(queue.purpose ?? '');
	/* One of its piles has never been counted: no figure and no stills until it is. */
	const loading = $derived(counting(card));

	/* The count's words for the number drawn; a group of queues says they are waiting. */
	const work = $derived(card.queues.filter((one) => one.pending).length);
	const counted = $derived(work > 1 ? 'waiting' : card.count === 1 ? queue.verb_one : queue.verb);

	/* Stills that could not be drawn, so the next one takes their place. */
	const missing = new SvelteSet<string>();
	const keyOf = (picture: { kind: string; id: string }) => `${picture.kind}:${picture.id}`;

	const strip = $derived(
		queue.preview.filter((one) => !missing.has(keyOf(one))).slice(0, STRIP_ACROSS * STRIP_ROWS)
	);

	function open(): void {
		if (opens) void goto(opens);
	}
</script>

<div class="board-card">
	<DecisionCard answers={opens ? door : undefined} opens={opens ?? undefined}>
		<SectionHeading band leading={queue.icon ? glyph : undefined}>
			{title}
		</SectionHeading>

		<!-- What the pile is for, in the queue's own sentence. Two lines kept, whatever it takes. -->
		<p class="purpose">{purpose}</p>

		{#if loading}
			<!-- Not counted yet: the figure and the stills keep their places until it is. -->
			<span class="counting" role="status" aria-busy="true" aria-label="Loading">
				<span class="figure"><Skeleton shape="title" /></span>
				<Skeleton shape="block" />
			</span>
		{:else}
			<!-- The lead: the number, and what it counts, said once. -->
			<p class="lead">
				<span class="n">{figureOf(card.count)}</span>
				<span class="verb">{counted}</span>
			</p>

			{#if settled(card)}
				<!-- Nothing waiting, said where the stills would be. -->
				<p class="caught-up">{CAUGHT_UP}</p>
			{:else if strip.length > 0}
				<!-- Keyed by position too: two folders can share a still. -->
				<span class="strip">
					{#each strip as picture, at (`${picture.kind}:${picture.id}:${at}`)}
						<Thumb
							kind={picture.kind}
							id={picture.id}
							art={picture.art}
							onmissing={() => missing.add(keyOf(picture))}
						/>
					{/each}
				</span>
			{/if}
			{#if opened === undefined && !settled(card)}
				<p class="elsewhere">{ON_A_WIDER_WINDOW}</p>
			{/if}
		{/if}
	</DecisionCard>
</div>

{#snippet glyph()}<span class="glyph">
		<Icon name={queue.icon as IconName} size={20} />
	</span>{/snippet}

<!-- Named with the card, so a screen reader can tell the buttons apart. -->
{#snippet door()}
	<span class="door">
		<Button trailing="arrow_forward" aria-label={`${REVIEW} ${title}`} onclick={open}>
			{REVIEW}
		</Button>
	</span>
{/snippet}

<style>
	.board-card {
		display: grid;
		min-inline-size: 0;
	}

	.glyph {
		display: flex;
		color: var(--sift-ink-2);
	}

	/* Two lines kept on every card; the clamp is a floor under the gate on the sentence. */
	.purpose {
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 2;
		line-clamp: 2;
		overflow: hidden;
		min-block-size: 2lh;
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	/* The lead: the number in the display face, and what it counts beside it on one baseline. */
	.lead {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: var(--space-1) var(--space-2);
		margin: 0;
	}

	.n {
		font: var(--text-display);
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink);
	}

	.verb {
		font: var(--text-h2);
		color: var(--sift-ink-2);
	}

	/* A card still being counted: the figure's bone at the figure's size, the stills' below it. */
	.counting {
		display: grid;
		gap: var(--space-2);
	}

	.figure {
		display: block;
		font: var(--text-display);
	}

	/* The card at nought, its one line where the stills would be; and a phone's, for its button. */
	.caught-up,
	.elsewhere {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	/* Two rows of six, each still a sixth of the card, square and cropped to fill. */
	.strip {
		display: grid;
		grid-template-columns: repeat(6, minmax(0, 1fr));
		gap: var(--space-1);
	}

	.strip :global(img) {
		display: block;
		inline-size: 100%;
		block-size: auto;
		aspect-ratio: 1 / 1;
	}

	/* The button stands where every Organize card's buttons stand: at the start of its line. */
	.door {
		display: flex;
		justify-content: var(--card-actions-justify, flex-end);
	}
</style>
