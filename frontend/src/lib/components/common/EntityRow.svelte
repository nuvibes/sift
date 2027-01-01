<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'EntityRow',
		category: 'composition',
		role: 'one kind of thing a file belongs to, as a glyph and a line of chips that can be opened out',
		basis: 'composes:Button,Tooltip',
		states: ['fits', 'overflows', 'opened out', 'with an adder']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no behaviour here for the library to own. */

	import type { Snippet } from 'svelte';
	import { counted } from '$lib/entity/entity-counts';
	import Button from './Button.svelte';
	import Tooltip from './Tooltip.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		icon: IconName;
		label: string;
		children: Snippet;
		adder?: Snippet;
	}

	let { icon, label, children, adder }: Props = $props();

	let open = $state(false);

	let box = $state<HTMLElement | null>(null);
	let run = $state<HTMLElement | null>(null);

	let hidden = $state(0);

	$effect(() => {
		const outer = box;
		const inner = run;
		if (!outer || !inner) return;
		const measure = () => {
			if (open) return;
			if (inner.getBoundingClientRect().width <= outer.clientWidth + 1) {
				hidden = 0;
				return;
			}
			const edge = outer.getBoundingClientRect().right + 1;
			const past = [...inner.children].filter((chip) => chip.getBoundingClientRect().right > edge);
			hidden = Math.max(1, past.length);
		};
		measure();
		const watch = new ResizeObserver(measure);
		watch.observe(outer);
		watch.observe(inner);
		return () => watch.disconnect();
	});
</script>

<div class="entity-row">
	<span class="kind">
		<Tooltip {label} placement="top">
			<span class="glyph" role="img" aria-label={label}>
				<Icon name={icon} size={20} />
			</span>
		</Tooltip>
	</span>

	<div class="line" class:open bind:this={box}>
		<div class="run" bind:this={run}>{@render children()}</div>
	</div>

	{#if adder}
		<div class="adder">{@render adder()}</div>
	{/if}

	{#if hidden > 0}
		<Button tone="quiet" class="see" onclick={() => (open = !open)}>
			{open ? 'Show fewer' : `Show ${counted(hidden)} more`}
		</Button>
	{/if}
</div>

<style>
	.entity-row {
		display: flex;
		align-items: flex-start;
		gap: var(--space-2);
	}

	.kind {
		display: flex;
		flex: none;
		align-items: center;
		block-size: var(--chip-height);
		color: var(--sift-ink-3);
	}

	.glyph {
		display: flex;
		align-items: center;
		block-size: var(--chip-height);
	}

	.line {
		flex: 1 1 auto;
		min-inline-size: 0;
		overflow: hidden;
	}

	.run {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		inline-size: max-content;
	}

	.line.open {
		overflow: visible;
	}

	.line.open .run {
		flex-wrap: wrap;
		inline-size: auto;
	}

	.adder {
		display: flex;
		flex: none;
		align-items: center;
	}

	.entity-row :global(.see) {
		flex: none;
		align-self: flex-start;
	}
</style>
