<script lang="ts">
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import PlayerBar from './PlayerBar.svelte';

	interface Props {
		onhold: () => void;
		onrelease: () => void;
	}

	let { onhold, onrelease }: Props = $props();
</script>

<PlayerBar
	position={0}
	duration={30}
	onseek={() => {}}
	playing={false}
	onplay={() => {}}
	shuffle={{ on: false, onpress: () => {} }}
	repeat={{ mode: 'loop_all', onpress: () => {} }}
	muted={false}
	volume={1}
	onmute={() => {}}
	onvolume={() => {}}
	tray={drawer}
	{onhold}
	{onrelease}
/>

{#snippet drawer()}
	<MenuButton label="Any menu" words="Any menu">
		<ContextMenuItem label="First" onselect={() => {}} />
	</MenuButton>
{/snippet}
