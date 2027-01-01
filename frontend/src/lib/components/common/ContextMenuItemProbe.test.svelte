<script lang="ts">
	import MenuButton from './MenuButton.svelte';
	import ContextMenuItem from './ContextMenuItem.svelte';

	let ticked = $state(false);
</script>

<MenuButton label="More for this file">
	<ContextMenuItem label="Copy link" onselect={() => {}} />
	<ContextMenuItem label="Compact rows" checked={ticked} onselect={() => (ticked = !ticked)} />
	<ContextMenuItem label="Add to">
		<ContextMenuItem label="Collection" onselect={() => {}} />
		<ContextMenuItem label="Photo Set" onselect={() => {}} />
	</ContextMenuItem>
</MenuButton>
