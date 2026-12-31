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
	<Empty scope="page" icon="box" title="No files match everything you selected">
		Deselect something to see more files.
	</Empty>
{:else}
	<Empty scope="page" icon="box" title="Nothing in here yet">This Collection is empty</Empty>
{/if}
