<script lang="ts">
	/* NOT ON THE GALLERY: "Show which" reads a live swap's files from the server. */
	/*
	 * The files of an offer counted under two or more of its people: the one named with its people,
	 * several counted with "Show which". Both offer screens say it.
	 */
	import { HistorySentence } from '$lib/components/common';
	import { allNamed, pieceOf } from '$lib/components/common/toast-pieces';
	import { filesSaid } from '$lib/entity/entity-counts';
	import ShowWhich from './ShowWhich.svelte';
	import { sharedFiles, type OfferScreen } from './swap';
	import type { SharedFile } from './wire';

	interface Props {
		screen: OfferScreen;
		/** The swap to read the list from; without one, several stay a count. */
		sessionId?: string | null;
		/** People by their place in the offer, where the screen's own rows do not carry them. */
		people?: ReadonlyMap<number, string>;
	}

	let { screen, sessionId = null, people: known }: Props = $props();

	const nameAt = $derived(
		new Map<number, string>([
			...(known ?? []),
			...[...screen.everyone, ...screen.rows].map((row) => [row.index, row.name] as const)
		])
	);

	/** "Clip 3 of 38 appears under Ada Byron and Orla Tennant.", and past two people a press. */
	function sharedLine(file: SharedFile) {
		const people = file.people.map((index) => nameAt.get(index) ?? 'another person');
		return [`${file.title} appears under `, ...allNamed(people), '.'].map(pieceOf);
	}
</script>

{#if screen.shared > 0}
	{#if screen.shared_file}
		<p class="note"><HistorySentence pieces={sharedLine(screen.shared_file)} /></p>
	{:else}
		<p class="note">
			{filesSaid(screen.shared)}
			{screen.shared === 1 ? 'appears' : 'appear'} under two or more of these people.
		</p>
		{#if sessionId}
			{@const id = sessionId}
			<ShowWhich total={screen.shared} read={(offset) => sharedFiles(id, offset)}>
				{#snippet row(file: SharedFile)}
					<HistorySentence pieces={sharedLine(file)} />
				{/snippet}
			</ShowWhich>
		{/if}
	{/if}
{/if}

<style>
	.note {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
