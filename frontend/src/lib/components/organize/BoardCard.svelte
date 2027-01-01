<script lang="ts" module>
	import { counting, type Card } from '$lib/organize/bands';

	export const REVIEW = 'Review';

	export const CAUGHT_UP = 'Nothing to review';

	export function settled(card: Card<unknown>): boolean {
		return card.count === 0 && !counting(card as Card<{ pending: boolean; count: number | null }>);
	}
</script>

<script lang="ts">
	import { goto } from '$app/navigation';
	import { SvelteSet } from 'svelte/reactivity';

	import Button from '$lib/components/common/Button.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import DecisionCard from '$lib/components/organize/DecisionCard.svelte';
	import Thumb from '$lib/components/organize/Thumb.svelte';
	import { counted as figureOf } from '$lib/entity/entity-counts';
	import type { IconName } from '$lib/design/icons';
	import { titleOf } from '$lib/organize/bands';
	import { drawnOnAPhone, ON_A_WIDER_WINDOW, wayIn } from '$lib/organize/panels';
	import type { Queue } from '$lib/organize/organize.svelte';

	const STRIP_ACROSS = 6;
	const STRIP_ROWS = 2;

	let { card }: { card: Card<Queue> } = $props();

	const queue = $derived(card.lead);
	const title = $derived(titleOf(card));
	const opened = $derived(phoneWidth.yes ? drawnOnAPhone(card.queues) : queue);
	const opens = $derived(opened ? wayIn(opened) : null);
	const purpose = $derived(queue.purpose ?? '');
	const loading = $derived(counting(card));

	const work = $derived(card.queues.filter((one) => one.pending).length);
	const counted = $derived(work > 1 ? 'waiting' : card.count === 1 ? queue.verb_one : queue.verb);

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

		<p class="purpose">{purpose}</p>

		{#if loading}
			<span class="counting" role="status" aria-busy="true" aria-label="Loading">
				<span class="figure"><Skeleton shape="title" /></span>
				<Skeleton shape="block" />
			</span>
		{:else}
			<p class="lead">
				<span class="n">{figureOf(card.count)}</span>
				<span class="verb">{counted}</span>
			</p>

			{#if settled(card)}
				<p class="caught-up">{CAUGHT_UP}</p>
			{:else if strip.length > 0}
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

	.counting {
		display: grid;
		gap: var(--space-2);
	}

	.figure {
		display: block;
		font: var(--text-display);
	}

	.caught-up,
	.elsewhere {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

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

	.door {
		display: flex;
		justify-content: var(--card-actions-justify, flex-end);
	}
</style>
