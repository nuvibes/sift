<script lang="ts">
	import ContextMenu from './ContextMenu.svelte';
	import ContextMenuItem from './ContextMenuItem.svelte';
	import MenuButton from './MenuButton.svelte';

	interface Props {
		heard: string[];
	}

	let { heard }: Props = $props();
</script>

<ContextMenu>
	<button
		type="button"
		class="probe-tile"
		onpointerdown={() => heard.push('tile pressed')}
		onclick={() => heard.push('tile opened')}
	>
		A tile
	</button>
	{#snippet items()}
		<ContextMenuItem label="Open" onselect={() => heard.push('tile menu row')} />
	{/snippet}
</ContextMenu>

<MenuButton label="Add this file to" words="Add to">
	<ContextMenuItem label="Collection" onselect={() => heard.push('picked Collection')} />
</MenuButton>
