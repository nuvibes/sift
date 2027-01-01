<script lang="ts">
	import type { Snippet } from 'svelte';
	import { untrack } from 'svelte';

	import Panel from '$lib/components/common/Panel.svelte';
	import { countUp } from '$lib/shell/motion.svelte';

	interface Props {
		label: string;
		value: number;
		format: (value: number) => string;
		counts?: boolean;
		size?: 'hero' | 'large' | 'small';
		tone?: 'plain' | 'lit';
		trend?: readonly number[];
		ground?: boolean;
		aside?: Snippet;
		caption?: Snippet;
	}

	let {
		label,
		value,
		format,
		counts = true,
		size = 'large',
		tone = 'plain',
		trend = [],
		ground = true,
		aside,
		caption
	}: Props = $props();

	const trendTop = $derived(Math.max(0, ...trend));

	let shown = $state<number | undefined>(undefined);
	let arrived = false;

	$effect(() => {
		const to = value;
		const moving = counts;
		return untrack(() => {
			shown = undefined;
			if (!moving || arrived) return () => {};
			arrived = true;
			return countUp(to, (at) => {
				shown = at === to ? undefined : at;
			});
		});
	});
</script>

{#snippet card()}
	<div class="figure-card {size}" class:lit={tone === 'lit'} class:bare={!ground}>
		<span class="label">{label}</span>
		<span class="value" data-final={format(value)}>
			<span class="count">{format(shown ?? value)}</span>
		</span>
		{#if aside}
			<span class="aside">{@render aside()}</span>
		{/if}
		{#if caption}
			<p class="caption">{@render caption()}</p>
		{/if}
		{#if trendTop > 0}
			<div class="trend" aria-hidden="true">
				{#each trend as one, index (index)}
					<span class="spark" style:block-size={`${(one / trendTop) * 100}%`}></span>
				{/each}
			</div>
		{/if}
	</div>
{/snippet}

{#if ground}
	<Panel tone="raised" corner="lg" inset="md">{@render card()}</Panel>
{:else}
	{@render card()}
{/if}

<style>
	.figure-card {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.label {
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.value {
		display: grid;
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink);
	}

	.large .value {
		font: var(--text-display-lg);
		letter-spacing: var(--tracking-display);
	}

	.small .value {
		font: var(--text-display);
		letter-spacing: var(--tracking-display);
	}

	.hero .value {
		font: var(--text-figure);
		letter-spacing: var(--tracking-display);
	}

	.lit {
		margin: calc(-1 * var(--space-3));
		padding: var(--space-5) var(--space-4);
		clip-path: inset(0 round var(--radius-lg));
		background-image: linear-gradient(
			160deg,
			var(--sift-accent-shade-1),
			var(--sift-accent-shade-2) 70%
		);
	}

	.lit.bare {
		margin: 0;
		padding: 0;
		clip-path: none;
		background-image: none;
	}

	.lit .value {
		color: var(--sift-accent-tint-1);
	}

	.lit .label,
	.lit .caption {
		color: var(--sift-ink);
	}

	.trend {
		display: flex;
		align-items: flex-end;
		gap: var(--chart-mark-gap);
		block-size: var(--space-8);
		margin-block-start: var(--space-2);
	}

	.spark {
		flex: 1;
		min-block-size: var(--chart-mark-gap);
		border-start-start-radius: var(--radius-sm);
		border-start-end-radius: var(--radius-sm);
		background: var(--sift-series-2);
		opacity: 0.85;
	}

	.lit .spark {
		background: var(--sift-accent-tint-2);
		opacity: 0.6;
	}

	.value::after {
		content: attr(data-final);
		visibility: hidden;
	}

	.count,
	.value::after {
		grid-area: 1 / 1;
	}

	.aside {
		display: flex;
		align-items: center;
		gap: var(--space-1);
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.caption {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}
</style>
