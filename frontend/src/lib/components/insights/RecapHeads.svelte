<script lang="ts">
	import { onMount } from 'svelte';

	import Empty from '$lib/components/common/Empty.svelte';
	import { recapShelf } from '$lib/library/recaps.svelte';

	interface Props {
		limit?: number;
		scope?: 'page' | 'block';
	}

	let { limit, scope = 'block' }: Props = $props();

	onMount(() => void recapShelf.load());

	const shown = $derived(
		limit === undefined ? recapShelf.recaps : recapShelf.recaps.slice(0, limit)
	);
	const more = $derived(recapShelf.recaps.length - shown.length);
</script>

{#if recapShelf.loaded && shown.length === 0}
	{#if scope === 'page'}
		<Empty scope="page" icon="event_repeat" title="No recaps yet">
			Sift creates a recap for each day, week, month and year with at least ten views.
		</Empty>
	{:else}
		<Empty scope="block">
			No recaps yet. Sift creates a recap for each day, week, month and year with at least ten
			views.
		</Empty>
	{/if}
{:else if shown.length > 0}
	<ul class="heads" data-live>
		{#each shown as head (head.id)}
			<li>
				<a class="head" href="/insights/recaps/{encodeURIComponent(head.id)}">
					<span class="title">{head.title}</span>
					{#if head.span}
						<span class="span">{head.span}</span>
					{/if}
					<span class="cards">{head.cards === 1 ? '1 card' : `${head.cards} cards`}</span>
				</a>
			</li>
		{/each}
	</ul>
	{#if more > 0}
		<a class="every" href="/insights/recaps" data-live>All {recapShelf.recaps.length} recaps</a>
	{/if}
{/if}

<style>
	.heads {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.head {
		display: flex;
		flex-wrap: wrap;
		align-items: baseline;
		gap: var(--space-1) var(--space-3);
		padding: var(--space-2) var(--space-3);
		border-radius: var(--radius-md);
		color: var(--sift-ink);
		text-decoration: none;
		transition: background-color var(--dur-instant) var(--ease);
	}

	.head:hover,
	.head:focus-visible {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
	}

	.title {
		font: var(--text-body);
	}

	.span,
	.cards {
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.cards {
		margin-inline-start: auto;
	}

	.every {
		display: inline-block;
		margin-block-start: var(--space-2);
		border-radius: var(--radius-sm);
		font: var(--text-label);
		color: var(--sift-accent-text);
		text-decoration: underline;
		text-decoration-color: transparent;
		text-underline-offset: 3px;
		transition: text-decoration-color var(--dur-instant) var(--ease);
	}

	.every:hover,
	.every:focus-visible {
		text-decoration-color: currentColor;
	}
</style>
