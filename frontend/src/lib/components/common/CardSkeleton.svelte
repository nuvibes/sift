<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'CardSkeleton',
		category: 'composition',
		role: 'one card of a wall before it arrives: its picture, name, line and marks',
		basis: 'composes:Skeleton',
		states: [
			'card',
			'a row of a phone',
			'a card of the board',
			'a group of faces',
			'a question about faces',
			'one face'
		]
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no skeleton in it, and nothing here is pressed. */

	/* The card's own boxes with nothing in them, so the one that lands is the same size. */
	import Skeleton from './Skeleton.svelte';

	interface Props {
		/** `card` is an `EntityCard`, `row` a phone's `EntityLine`; the rest are Organize's own. */
		shape?: 'card' | 'row' | 'board' | 'faces' | 'decision' | 'face';
		/** What a `card` carries under its marks: one more line, or a question's two lines and its
		 *  two presses. On a `face`, the line of its own presses. */
		more?: 'line' | 'answers';
	}

	let { shape = 'card', more }: Props = $props();

	/* Two rows of six stills, as `BoardCard` and a group of faces draw them. */
	const STILLS = Array.from({ length: 12 }, (_, at) => at);
</script>

{#snippet stills()}
	<span class="stills">
		{#each STILLS as at (at)}<span class="still"><Skeleton shape="block" fill /></span>{/each}
	</span>
{/snippet}

{#if shape === 'row'}
	<div class="line" aria-hidden="true">
		<span class="round"><Skeleton shape="block" fill /></span>
		<span class="words">
			<span class="name"><Skeleton /></span>
			<span class="said"><Skeleton /></span>
		</span>
	</div>
{:else if shape === 'face'}
	<div class="one" aria-hidden="true">
		<span class="still"><Skeleton shape="block" fill /></span>
		<span class="said middle"><Skeleton /></span>
		{#if more}<span class="said middle pressed"><Skeleton /></span>{/if}
	</div>
{:else if shape !== 'card'}
	<div class="pile" class:asked={shape === 'decision'} aria-hidden="true">
		{#if shape !== 'board'}{@render stills()}{/if}
		{#if shape === 'decision'}<span class="purpose one-line"><Skeleton /></span>{/if}
		<span class="heading"><Skeleton /></span>
		{#if shape === 'decision'}
			<span class="purpose"><Skeleton lines={2} /></span>
		{:else if shape === 'board'}
			<span class="purpose"><Skeleton lines={2} /></span>
			<span class="figure"><Skeleton /></span>
			{@render stills()}
		{:else}
			<span class="purpose one-line"><Skeleton /></span>
		{/if}
		<span class="press"><Skeleton shape="block" fill /></span>
	</div>
{:else}
	<div class="card" aria-hidden="true">
		<span class="face"><Skeleton shape="block" fill /></span>
		<span class="body">
			<span class="name"><Skeleton /></span>
			<span class="under"><Skeleton /></span>
			<span class="marks"><Skeleton /></span>
			{#if more}<span class="under"><Skeleton /></span>{/if}
			{#if more === 'answers'}
				<span class="link"><Skeleton /></span>
				<span class="press end"><Skeleton shape="block" fill /></span>
			{/if}
		</span>
	</div>
{/if}

<style>
	/* One step up on a card's own ground, or its blocks would not show. */
	.card,
	.pile,
	.one {
		--bone-light: var(--sift-surface-4);
	}

	.card :global(.bone),
	.pile :global(.bone),
	.one :global(.bone) {
		background: var(--sift-surface-3);
	}

	.card {
		/* As tall as the wall's cards stood last time, where the wall keeps that. */
		min-block-size: var(--card-room, 0);
		display: flex;
		flex-direction: column;
		border: 1px solid transparent;
		border-radius: var(--tile-radius);
		background: var(--sift-card);
		overflow: hidden;
	}

	.face {
		display: block;
		aspect-ratio: 2 / 3;
	}

	.body {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		padding: var(--space-3);
	}

	/* Each line as tall as the words that land in it, the bone in its middle. */
	.name,
	.said,
	.under,
	.marks {
		display: grid;
		align-items: center;
		inline-size: 70%;
		block-size: 1lh;
		font: var(--text-body);
	}

	.under,
	.said {
		inline-size: 45%;
		font: var(--text-label);
	}

	.under {
		block-size: calc(var(--space-4) + var(--space-half));
	}

	/* A card's two presses, at its far edge: a link's line, then the button. */
	.link {
		display: grid;
		align-items: center;
		align-self: end;
		inline-size: 40%;
		block-size: var(--control-height);
		font: var(--text-body);
	}

	/* A phone's presses stand a step further under the words. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.link {
			margin-block-start: var(--space-4);
		}
	}

	.end {
		align-self: end;
	}

	.marks {
		inline-size: 30%;
		block-size: calc(1lh + 2 * var(--space-1));
		font: var(--text-data);
	}

	/* A decision card: its ground, its inset and the gap between its parts. */
	.pile {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
		padding: var(--space-3);
		border: 1px solid transparent;
		border-radius: var(--radius-lg);
		background: var(--sift-card);
	}

	/* A question's parts stand a step further apart than a group's. */
	.asked {
		gap: var(--space-3);
	}

	/* On a phone the question takes a second line. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.asked .heading {
			block-size: calc(1lh + var(--space-3));
		}

		/* And the presses under a face are a finger tall. */
		.pressed {
			block-size: calc(1lh + var(--space-3));
		}
	}

	.heading,
	.purpose,
	.figure {
		display: grid;
		align-items: center;
		font: var(--text-body-sm);
	}

	.heading {
		inline-size: 40%;
		block-size: var(--space-5);
	}

	.purpose {
		block-size: 2lh;
	}

	.purpose.one-line {
		inline-size: 60%;
		block-size: 1lh;
	}

	.figure {
		inline-size: 35%;
		block-size: 1lh;
		font: var(--text-display);
	}

	.stills {
		display: grid;
		grid-template-columns: repeat(6, minmax(0, 1fr));
		gap: var(--space-1);
	}

	.still {
		display: block;
		aspect-ratio: 1;
		border-radius: var(--radius-sm);
	}

	.press {
		display: block;
		inline-size: calc(2 * var(--space-12));
		block-size: var(--control-height);
		border-radius: var(--radius-md);
	}

	.one {
		display: grid;
		gap: var(--space-1);
		padding: var(--space-1);
		border-radius: var(--radius-md);
		background: var(--sift-card);
	}

	.middle {
		justify-self: center;
	}

	.line {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		padding-block: var(--space-2);
		border-block-end: 1px solid var(--sift-line);
	}

	.round {
		flex: none;
		inline-size: var(--touch-target);
		block-size: var(--touch-target);
		border-radius: var(--radius-full);
	}

	.words {
		flex: 1;
		min-inline-size: 0;
	}
</style>
