<script lang="ts">
	/*
	 * A file whose bytes Sift cannot reach, said the same way for a picture and a video.
	 *
	 * The row is still in the library (its facts are below the stage), so this says what is known
	 * and what the likely reasons are, never "not found": the file is found, its bytes are not.
	 * The glyph is the one the tile's gone mark wears, distinct from the hidden mark's crossed eye.
	 */
	import { Empty } from '$lib/components/common';

	interface Props {
		/** A scan of a library folder it was in is waiting or running, which finds it if it moved. */
		scanQueued?: boolean;
	}

	let { scanQueued = false }: Props = $props();
</script>

<Empty scope="page" icon="unknown_document" title="Sift can't reach this file">
	The file is still in your library, but it isn't where Sift last saw it. {#if scanQueued}
		Sift is about to scan its library folder, which finds the file if you moved it.
	{:else}
		Connect its drive, or scan its library folder if you moved the file.
	{/if}
</Empty>
