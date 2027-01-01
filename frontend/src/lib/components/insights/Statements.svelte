<script lang="ts">
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import type { HistoryPiece } from '$lib/components/common/history';

	interface Props {
		lines: readonly (readonly HistoryPiece[])[];
	}

	let { lines }: Props = $props();
</script>

{#if lines.length > 0}
	<div class="statements">
		{#each lines as line, index (index)}
			<p><HistorySentence pieces={line} /></p>
		{/each}
	</div>
{/if}

<style>
	.statements {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		max-inline-size: 72ch;
	}

	p {
		margin: 0;
		font: var(--text-body);
		color: var(--sift-ink);
	}
</style>
