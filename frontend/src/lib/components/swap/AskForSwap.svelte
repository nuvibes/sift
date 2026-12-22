<script lang="ts">
	/*
	 * The one question before a guest's request for a swap is sent, whatever was asked for and from
	 * whichever menu (`swapAsk`).
	 * NOT ON THE GALLERY: it draws nothing until a guest presses Ask for a swap, and the dialog it
	 * draws has its own entry.
	 */
	import { ConfirmDialog, FirstFew, Fold, ShowMore } from '$lib/components/common';
	import { swapAsk } from '$lib/swap/ask.svelte';
	import { REQUEST_WORDS } from '$lib/swap/requests';

	const steps = $derived.by(() => {
		const { names } = swapAsk.asking;
		return new FirstFew(() => names.length);
	});
</script>

<!-- Names and no links: a file opened from here would leave the question behind it. -->
{#snippet which()}
	{#if swapAsk.asking.names.length > 1}
		<Fold summary="Show which">
			<ul>
				{#each steps.of(swapAsk.asking.names) as name, at (at)}
					<li>{name ?? 'A file'}</li>
				{/each}
			</ul>
			<ShowMore of={steps} noun="files" />
		</Fold>
	{/if}
{/snippet}

<ConfirmDialog
	bind:open={swapAsk.open}
	title={swapAsk.title}
	consequence={swapAsk.consequence}
	confirmLabel={REQUEST_WORDS.ask}
	destructive={false}
	extra={which}
	onconfirm={() => void swapAsk.send()}
/>

<style>
	ul {
		display: grid;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		font: var(--text-body-sm);
		list-style: none;
	}

	li {
		overflow-wrap: anywhere;
	}
</style>
