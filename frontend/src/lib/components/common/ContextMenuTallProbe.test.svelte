<script lang="ts">
	import ContextMenu from './ContextMenu.svelte';
	import ContextMenuItem from './ContextMenuItem.svelte';

	let { holdOpens = false }: { holdOpens?: boolean } = $props();

	const rows = Array.from({ length: 30 }, (_, at) => `Row ${at + 1}`);
</script>

<ContextMenu label="Actions" {holdOpens}>
	{#snippet items()}
		{#each rows as row (row)}
			<ContextMenuItem label={row} onselect={() => {}} />
		{/each}
	{/snippet}
	<div>A cell near the bottom of the window</div>
</ContextMenu>
