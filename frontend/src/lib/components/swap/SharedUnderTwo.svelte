<script lang="ts">
	/* NOT ON THE GALLERY: "Show which" reads a live swap's files from the server. */
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import { allNamed, pieceOf } from '$lib/components/common/toast-pieces';
	import { filesSaid } from '$lib/entity/entity-counts';
	import ShowWhich from './ShowWhich.svelte';
	import { sharedFiles, type OfferScreen } from './swap';
	import type { SharedFile } from './wire';

	interface Props {
		screen: OfferScreen;
		sessionId?: string | null;
		people?: ReadonlyMap<number, string>;
	}

	let { screen, sessionId = null, people: known }: Props = $props();

	const nameAt = $derived(
		new Map<number, string>([
			...(known ?? []),
			...[...screen.everyone, ...screen.rows].map((row) => [row.index, row.name] as const)
		])
	);

	function sharedLine(file: SharedFile) {
		const people = file.people.map((index) => nameAt.get(index) ?? 'another Person');
		return [`${file.title} appears under `, ...allNamed(people), '.'].map(pieceOf);
	}
</script>

{#if screen.shared > 0}
	{#if screen.shared_file}
		<p class="note"><HistorySentence pieces={sharedLine(screen.shared_file)} /></p>
	{:else}
		<p class="note">
			{filesSaid(screen.shared)}
			{screen.shared === 1 ? 'appears' : 'appear'} under two or more of these People.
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
