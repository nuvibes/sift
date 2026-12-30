<script lang="ts">
	/*
	 * A block's statements, each a sentence the server built as pieces and `HistorySentence` draws.
	 *
	 * The client composes no sentence: no word here is joined to a figure, no name is looked for
	 * inside a line, and a statement the server did not send is not written. A named thing arrives
	 * as a piece with its address, so a person, a Site or a file in a sentence is the way to it.
	 */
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
