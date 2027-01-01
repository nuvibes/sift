<script lang="ts">
	import ContextMenu from './ContextMenu.svelte';
	import ContextMenuItem from './ContextMenuItem.svelte';
</script>

<ContextMenu label="Actions">
	{#snippet items()}
		<ContextMenuItem label="Copy link" onselect={() => {}} />
		<ContextMenuItem label="Add to">
			<ContextMenuItem label="Collection" onselect={() => {}} />
		</ContextMenuItem>
	{/snippet}
	<div>A cell</div>
</ContextMenu>
