<script lang="ts" generics="Row extends { value: number; said: string }">
	import type { Snippet } from 'svelte';

	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import { BEHIND } from '$lib/components/charts/series';

	interface Props {
		title?: string;
		rows: readonly Row[];
		most?: number;
		name: Snippet<[Row]>;
		cover?: Snippet<[Row]>;
		lead?: boolean;
	}

	let { title, rows, most = 5, name, cover, lead = false }: Props = $props();

	const shown = $derived(rows.slice(0, most));
	const first = $derived(lead ? (shown[0] ?? null) : null);
	const rest = $derived(lead ? shown.slice(1) : shown);
	const top = $derived(Math.max(0, ...shown.map((row) => row.value)));
</script>

<section class="ranked-list">
	{#if title}
		<SectionHeading band>{title}</SectionHeading>
	{/if}
	{#if first}
		<div class="first">
			{#if cover}
				<span class="lead-cover">{@render cover(first)}</span>
			{/if}
			<span class="first-words">
				<span class="rank">1</span>
				<span class="name first-name">{@render name(first)}</span>
				<span class="first-figure">{first.said}</span>
			</span>
		</div>
	{/if}
	<ol start={first ? 2 : 1}>
		{#each rest as row, index (index)}
			<li>
				{#if lead}
					<span class="rank small">{index + 2}</span>
				{/if}
				<span
					class="share"
					aria-hidden="true"
					style:inline-size={`${top > 0 ? (row.value / top) * 100 : 0}%`}
					style:background-color={BEHIND}
				></span>
				{#if cover}
					<span class="cover">{@render cover(row)}</span>
				{/if}
				<span class="name">{@render name(row)}</span>
				<span class="figure">{row.said}</span>
			</li>
		{/each}
	</ol>
</section>

<style>
	.ranked-list {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	ol {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	li {
		--before: 0px;
		position: relative;
		display: flex;
		flex-wrap: wrap;
		align-content: center;
		align-items: center;
		gap: 0 var(--space-2);
		min-inline-size: 0;
		padding: var(--space-1) var(--space-2);
		font: var(--text-body-sm);
	}

	.share {
		position: absolute;
		inset-block: 0;
		inset-inline-start: 0;
		border-radius: var(--radius-sm);
	}

	.cover,
	.name,
	.figure {
		position: relative;
	}

	.first {
		display: flex;
		align-items: flex-end;
		gap: var(--space-4);
		min-inline-size: 0;
		padding-block-end: var(--space-2);
	}

	.lead-cover {
		flex: none;
		inline-size: var(--lead-cover);
		block-size: var(--lead-cover);
		overflow: hidden;
		border-radius: var(--radius-md);
		box-shadow: var(--elev-2);
	}

	.first-words {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.rank {
		font: var(--text-display);
		letter-spacing: var(--tracking-display);
		font-variant-numeric: tabular-nums;
		color: var(--sift-accent-tint-1);
	}

	.rank.small {
		position: relative;
		flex: none;
		min-inline-size: var(--space-4);
		font: var(--text-label);
		letter-spacing: normal;
		color: var(--sift-ink-3);
	}

	.first-name {
		overflow: hidden;
		font: var(--text-h2);
		letter-spacing: var(--tracking-h2);
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.first-figure {
		font: var(--text-body-sm);
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink-2);
	}

	.cover {
		flex: none;
		inline-size: var(--list-cover);
		block-size: var(--list-cover);
		overflow: hidden;
		border-radius: var(--radius-sm);
	}

	.name {
		flex: 1;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
		color: var(--sift-ink);
	}

	li > .name {
		display: -webkit-box;
		flex: 1 1 min-content;
		max-inline-size: calc(100% - var(--before));
		overflow-wrap: break-word;
		white-space: normal;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 2;
		line-clamp: 2;
	}

	li:has(> .cover) {
		--before: calc(var(--list-cover) + var(--space-2));
	}

	li:has(> .rank) {
		--before: calc(var(--space-4) + var(--space-2));
	}

	li:has(> .rank):has(> .cover) {
		--before: calc(var(--space-4) + var(--list-cover) + 2 * var(--space-2));
	}

	.name :global(a) {
		color: var(--sift-ink);
		text-decoration: underline;
		text-decoration-color: transparent;
		text-underline-offset: 3px;
		transition:
			color var(--dur-instant) var(--ease),
			text-decoration-color var(--dur-instant) var(--ease);
	}

	.name :global(a:hover),
	.name :global(a:focus-visible) {
		color: var(--sift-accent-text);
		text-decoration-color: currentColor;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		li {
			isolation: isolate;
			min-block-size: var(--ranked-row, var(--touch-target));
		}

		.first {
			position: relative;
		}

		.share {
			z-index: -1;
		}

		.name,
		.name :global(a) {
			position: static;
		}

		.name :global(a)::after {
			content: '';
			position: absolute;
			inset: 0;
		}
	}

	.figure {
		flex: none;
		margin-inline-start: auto;
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink-2);
	}
</style>
