<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Skeleton',
		category: 'primitive',
		role: 'the shape of something not yet loaded, with a moving highlight',
		basis: 'own',
		states: ['line', 'block', 'circle', 'filling its box']
	} satisfies DesignEntry;

	export type SkeletonShape = 'text' | 'title' | 'block' | 'circle';
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no skeleton in it. */

	import { motion } from '$lib/shell/motion.svelte';

	interface Props {
		shape?: SkeletonShape;
		lines?: number;
		fill?: boolean;
	}

	let { shape = 'text', lines = 1, fill = false }: Props = $props();

	const rows = $derived(shape === 'text' ? Math.max(1, lines) : 1);
</script>

<span class="stack" class:fill aria-hidden="true">
	{#each Array.from({ length: rows }, (_, at) => at) as at (at)}
		<span
			class="bone {shape}"
			class:shimmer={!motion.reduced}
			class:last={shape === 'text' && rows > 1 && at === rows - 1}
		></span>
	{/each}
</span>

<style>
	.stack {
		display: grid;
		gap: var(--space-2);
		inline-size: 100%;
	}

	.bone {
		position: relative;
		display: block;
		overflow: hidden;
		background: var(--sift-surface-2);
		border-radius: var(--radius-sm);
	}

	.shimmer::after {
		content: '';
		position: absolute;
		inset: 0;
		background: linear-gradient(
			100deg,
			transparent 20%,
			var(--bone-light, var(--sift-surface-3)) 50%,
			transparent 80%
		);
		translate: -100% 0;
		animation: sweep var(--dur-loop) var(--ease) infinite;
	}

	.text {
		block-size: 0.85em;
	}

	.text.last {
		inline-size: 62%;
	}

	.title {
		block-size: 1.4em;
		inline-size: 45%;
		border-radius: var(--radius-md);
	}

	.block {
		block-size: 100%;
		min-block-size: var(--space-12);
		border-radius: var(--radius-lg);
	}

	.circle {
		aspect-ratio: 1;
		border-radius: var(--radius-full);
	}

	.fill {
		block-size: 100%;
		border-radius: inherit;
	}

	.fill .bone {
		block-size: 100%;
		min-block-size: 0;
		border-radius: inherit;
	}

	:global(:root[data-motion='reduce']) .shimmer::after {
		animation: none;
	}
</style>
