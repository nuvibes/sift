<script lang="ts">
	/* NOT ON THE GALLERY: it reads the files from a cut-off swap's own route. */
	/*
	 * What a cut-off swap leaves in place. One file here is named; several open to a list of them.
	 */
	import { HistorySentence } from '$lib/components/common';
	import { pieceOf } from '$lib/components/common/toast-pieces';
	import { thingPiece, type ReceiptThing } from './receipt';
	import ShowWhich from './ShowWhich.svelte';
	import { addedFiles, keptFiles, type SwapSession } from './swap';

	interface Props {
		session: SwapSession;
	}

	let { session }: Props = $props();

	const kept = $derived(keptFiles(session));
	const id = $derived(session.id);
	const single = $derived(kept.count === 1);

	/* The one file by name, once read; until then, and where it can't be read, the count is said. */
	let only = $state<ReceiptThing | null>(null);
	$effect(() => {
		only = null;
		if (!single) return;
		let current = true;
		void addedFiles(id).then(
			({ files }) => {
				if (current) only = files[0]?.name ? files[0] : null;
			},
			() => {}
		);
		return () => (current = false);
	});
</script>

{#if only}
	<p class="kept">
		<HistorySentence
			pieces={['The file ', thingPiece(only), ' is already in your library and stays there.'].map(
				pieceOf
			)}
		/>
	</p>
{:else if kept.here}
	<p class="kept">{kept.here}</p>
{/if}
{#if kept.count > 1}
	<ShowWhich
		total={kept.count}
		read={async (offset) => {
			const { files, total } = await addedFiles(id, offset);
			return { files, listed: total };
		}}
	>
		{#snippet row(file: ReceiptThing)}
			<HistorySentence pieces={[pieceOf(thingPiece(file))]} />
		{/snippet}
	</ShowWhich>
{/if}
{#if kept.there}<p class="kept">{kept.there}</p>{/if}

<style>
	.kept {
		margin: 0;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
		overflow-wrap: anywhere;
	}
</style>
