<script lang="ts">
	/* A Collection with no file to draw: the picks left none, or none was ever added. */
	import { Empty } from '$lib/components/common';

	interface Props {
		/** Something is picked on the page. */
		narrowed: boolean;
	}

	let { narrowed }: Props = $props();
</script>

{#if narrowed}
	<Empty scope="page" icon="box" title="No file here matches everything you picked">
		Remove a pick to see more of this Collection.
	</Empty>
{:else}
	<Empty scope="page" icon="box" title="Nothing in here yet">
		Drag files from the library onto this page to add them.
	</Empty>
{/if}
