<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import KeyEcho from '$lib/components/common/KeyEcho.svelte';
	import TargetEdge from '$lib/components/common/TargetEdge.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { arrive } from '$lib/shell/motion.svelte';
	import type { CellEcho } from '$lib/theater/echoes';

	interface Props {
		number: number;
		numbered: boolean;
		quiet: boolean;
		marked: boolean;
		chosen: boolean;
		aimed: boolean;
		hovered?: boolean;
		told?: number | null;
		flashing: number | null;
		onflashed: () => void;
		waits: boolean;
		echo: CellEcho | null;
	}

	let {
		number,
		numbered,
		quiet,
		marked,
		chosen,
		aimed,
		hovered = false,
		told = null,
		flashing,
		onflashed,
		waits,
		echo
	}: Props = $props();

	const edged = $derived(aimed || hovered || (chosen && !quiet));

	const WAITS_WORDS = 'The new filter applies after this file ends';
</script>

{#if numbered}
	<span class="at" class:shown={hovered || aimed} class:beside={marked} aria-hidden="true">
		{number}
	</span>
	{#key told}
		{#if told !== null}
			<span class="at told" class:beside={marked} aria-hidden="true">{number}</span>
		{/if}
	{/key}
{/if}

{#if hovered && !aimed}
	<span class="lit" aria-hidden="true"></span>
{/if}

{#if edged}
	<span
		class="edge"
		data-aimed={aimed || undefined}
		aria-hidden="true"
		transition:arrive={{ pace: 'base' }}
	>
		<TargetEdge radius="stage" wash={aimed} />
	</span>
{/if}

{#key flashing}
	{#if flashing !== null}
		<span class="chose" aria-hidden="true" onanimationend={onflashed}></span>
	{/if}
{/key}

<span class="hearing" class:up={marked} aria-hidden={!marked}>
	<Icon name="volume_up" size={20} label="Sound is playing from this cell" />
</span>

{#if waits}
	<span class="waits">
		<Tooltip label={WAITS_WORDS} placement="bottom">
			<Icon name="filter_alt" size={20} label={WAITS_WORDS} />
		</Tooltip>
	</span>
{/if}

<div class="echo-spot">
	<KeyEcho
		icon={echo?.icon ?? 'repeat'}
		label={echo?.label ?? ''}
		detail={echo?.detail}
		muted={echo?.muted ?? false}
		press={echo?.press ?? 0}
	/>
</div>

<style>
	.edge,
	.lit {
		position: absolute;
		inset: 0;
		z-index: 5;
		border-radius: var(--stage-radius, 0);
		pointer-events: none;
	}

	.lit {
		z-index: 4;
		background: color-mix(in srgb, var(--sift-ink) var(--layer-hover), transparent);
		animation: appear var(--dur-instant) var(--ease);
	}

	.at {
		position: absolute;
		z-index: 4;
		pointer-events: none;
		inset-block-start: var(--space-2);
		inset-inline-start: var(--space-2);
		opacity: 0;
		transition: opacity var(--dur-fast) var(--ease);
		min-inline-size: var(--space-6);
		padding: var(--space-half) var(--space-1);
		border-radius: var(--radius-sm);
		background: var(--sift-scrim);
		color: var(--sift-ink);
		font: var(--text-label);
		font-variant-numeric: tabular-nums;
		text-align: center;
	}

	.at.shown {
		opacity: 1;
	}

	.at.told {
		animation: flash calc(var(--dur-ambient) * 2) var(--ease) both;
	}

	.at.beside {
		inset-block-start: var(--space-3);
		inset-inline-start: calc(var(--space-3) + var(--space-8) + var(--space-1));
	}

	.chose {
		position: absolute;
		inset: 0;
		z-index: 5;
		border-radius: var(--stage-radius, 0);
		background: var(--sift-accent-wash);
		pointer-events: none;
		animation: flash calc(var(--dur-base) * 3) var(--ease) both;
	}

	.echo-spot {
		position: absolute;
		inset-block-start: var(--space-3);
		inset-inline-start: var(--space-3);
		z-index: 5;
		pointer-events: none;
	}

	.hearing,
	.waits {
		opacity: 0;
		pointer-events: none;
		transition: opacity var(--dur-base) var(--ease);
		position: absolute;
		inset-block-start: var(--space-3);
		inset-inline-start: var(--space-3);
		z-index: 4;
		display: grid;
		place-items: center;
		inline-size: var(--space-8);
		block-size: var(--space-8);
		border-radius: var(--radius-md);
		background: var(--sift-scrim-strong);
		color: var(--sift-ink);
	}

	.hearing.up {
		opacity: 1;
	}

	.waits {
		opacity: 1;
		pointer-events: auto;
		cursor: default;
		inset-inline-start: auto;
		inset-inline-end: var(--space-3);
	}
</style>
