<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import type { components } from '$lib/api/schema';
	import { INSIGHTS_WORDS } from '$lib/components/insights/words';

	type Figure = components['schemas']['Figure'];

	let { figures }: { figures: readonly Figure[] } = $props();

	const defined = $derived(figures.filter((figure) => figure.defines.length > 0));
	let held = $state(false);
</script>

{#if defined.length > 0}
	<span class="defines">
		<Tooltip label={INSIGHTS_WORDS.defines} {held}>
			{#snippet detail()}
				{#each defined as one, index (index)}
					<span class="defined">
						{#if defined.length > 1}<strong>{one.label}</strong>{/if}
						<HistorySentence pieces={one.defines} />
					</span>
				{/each}
			{/snippet}
			<Button
				tone="ghost"
				icon="info"
				aria-label={INSIGHTS_WORDS.defines}
				onclick={() => (held = !held)}
				onkeydown={(event: KeyboardEvent) => {
					if (event.key === 'Escape') held = false;
				}}
				onblur={() => (held = false)}
			/>
		</Tooltip>
	</span>
{/if}

<style>
	.defines {
		position: absolute;
		inset-block-start: var(--space-2);
		inset-inline-end: var(--space-2);
		z-index: 1;
	}

	@container board-tile (width < 110px) {
		.defines {
			display: none;
		}
	}

	.defined {
		display: block;
	}
</style>
