<script lang="ts">
	import Empty from '$lib/components/common/Empty.svelte';

	interface Props {
		narrowed: boolean;
	}

	let { narrowed }: Props = $props();
</script>

{#if narrowed}
	<Empty scope="page" icon="box" title="No files match everything you selected">
		Deselect something to see more files.
	</Empty>
{:else}
	<Empty scope="page" icon="box" title="No files yet">This Collection is empty</Empty>
{/if}
