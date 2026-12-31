<script lang="ts">
	/*
	 * A file whose bytes Sift cannot reach, said the same way for a picture and a video.
	 *
	 * The row is still in the library (its facts are below the stage), so this says what is known
	 * and what the likely reasons are, never "not found": the file is found, its bytes are not.
	 * The glyph is the one the tile's gone mark wears, distinct from the hidden mark's crossed eye.
	 */
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import { Empty } from '$lib/components/common';
	import { libraryChanges, WalkingPace, whenChanged } from '$lib/library/changes.svelte';

	interface Props {
		id: string;
		/** A scan of a library folder it was in is waiting or running, which finds it if it moved. */
		scanQueued?: boolean;
		/** In the small panel, where the fact alone fits between the arrows: full size says the rest. */
		compact?: boolean;
	}

	let { id, scanQueued = false, compact = false }: Props = $props();

	/* The small panel stands on other screens, with the file's name nowhere on it, so it is read
	   here; a file that may not be named, or a read that fails, leaves the plain sentence. */
	let name = $state<string | null>(null);
	async function read(): Promise<void> {
		if (!compact) return;
		const wanted = id;
		const file = await api
			.get<components['schemas']['AssetDetail']>(`/assets/${encodeURIComponent(wanted)}`)
			.catch(() => null);
		if (wanted !== id) return;
		name = file && !file.concealed ? file.filename || file.original_filename || null : null;
	}
	$effect(() => {
		name = null;
		void read();
	});
	/* It may be renamed or hidden while the panel stands. */
	whenChanged(libraryChanges, new WalkingPace(read));
</script>

{#if compact}
	<div class="small">
		<Empty scope="block" icon="unknown_document">Sift can't reach {name ?? 'this file'}.</Empty>
	</div>
{:else}
	<Empty scope="page" icon="unknown_document" title="Sift can't reach this file">
		The file is still in your library, but it isn't where Sift last saw it. {#if scanQueued}
			Sift is about to scan its library folder, which finds the file if you moved it.
		{:else}
			Connect its drive, or scan its library folder if you moved the file.
		{/if}
	</Empty>
{/if}

<style>
	.small {
		display: grid;
		place-items: center;
		block-size: 100%;
		overflow-wrap: anywhere;
		/* Clear of the arrows at the picture's edges: their inset, their size and a gap. */
		padding: var(--space-4) calc(var(--space-2) + var(--control-height) + var(--space-2));
	}
</style>
