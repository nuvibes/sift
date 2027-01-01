<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ProgressBar',
		category: 'composition',
		role: 'how far through, as a bar, known or not',
		basis: 'bits-ui:Progress',
		states: ['determinate', 'indeterminate', 'paused']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import { Progress } from 'bits-ui';

	interface Props {
		value?: number | null;
		max?: number;
		label: string;
		paused?: boolean;
	}

	let { value = 0, max = 100, label, paused = false }: Props = $props();

	const width = $derived(
		value === null ? undefined : `${Math.min(100, Math.max(0, (value / max) * 100))}%`
	);

	let back = $state(false);
	let last: number | null = null;
	$effect.pre(() => {
		const now = value === null ? null : value / max;
		back = last !== null && now !== null && now < last;
		last = now;
	});
</script>

<Progress.Root {value} {max} aria-label={label}>
	{#snippet child({ props })}
		<div {...props} class="track" class:paused data-live>
			<div
				class="fill"
				class:back
				class:indeterminate={value === null && !paused}
				style:inline-size={width}
			></div>
		</div>
	{/snippet}
</Progress.Root>

<style>
	.track {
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

	.fill.back {
		transition: none;
	}

	.track.paused .fill {
		background: var(--sift-ink-4);
	}

	.fill.indeterminate {
		inline-size: 35%;
		--sweep-to: 386%;
		animation: sweep var(--dur-loop) var(--ease) infinite;
	}

	:global(:root[data-motion='reduce']) .fill.indeterminate {
		inline-size: 100%;
		opacity: 0.4;
		animation: none;
	}
</style>
