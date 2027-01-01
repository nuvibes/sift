<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Meter',
		category: 'composition',
		role: 'a measurement within a known range, which can go up or down',
		basis: 'bits-ui:Meter',
		states: ['default', 'own fill']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import { Meter } from 'bits-ui';

	interface Props {
		value: number;
		max?: number;
		label: string;
		fill?: Snippet<[number]>;
	}

	let { value, max = 100, label, fill }: Props = $props();

	const fraction = $derived(max > 0 ? Math.min(1, Math.max(0, value / max)) : 0);
</script>

<Meter.Root {value} min={0} {max} aria-label={label} class="meter-track">
	{#if fill}
		{@render fill(fraction)}
	{:else}
		<div class="fill" style:inline-size={`${fraction * 100}%`}></div>
	{/if}
</Meter.Root>

<style>
	:global(.meter-track) {
		position: relative;
		block-size: var(--space-1);
		inline-size: 100%;
		border-radius: var(--radius-full);
		background: var(--sift-surface-4);
		overflow: hidden;
	}

	.fill {
		block-size: 100%;
		border-radius: var(--radius-full);
		background: var(--sift-accent);
		transition: inline-size var(--dur-base) var(--ease);
	}
</style>
