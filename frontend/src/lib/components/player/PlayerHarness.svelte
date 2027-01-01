<script lang="ts">
	import MediaStage from './MediaStage.svelte';
	import Player from './Player.svelte';
	import type { SpriteSheet } from '$lib/player/trickplay';
	import type { FileFacts } from '$lib/player/facts';
	import type { SittingPlace } from '$lib/player/sitting.svelte';

	let {
		id = 'asset-1',
		sprite = null,
		art = null,
		file = null,
		compact = false,
		draggable = false,
		onprevious,
		onnext,
		onplayedthrough,
		place,
		held
	}: {
		id?: string;
		sprite?: SpriteSheet | null;
		art?: string | null;
		file?: FileFacts | null;
		compact?: boolean;
		draggable?: boolean;
		onprevious?: () => void;
		onnext?: () => void;
		onplayedthrough?: () => void;
		place?: SittingPlace;
		held?: (player: ReturnType<typeof Player>) => void;
	} = $props();

	let player = $state<ReturnType<typeof Player> | null>(null);
	$effect(() => {
		if (player) held?.(player);
	});
</script>

<MediaStage>
	{#snippet media()}
		<Player
			bind:this={player}
			{id}
			{sprite}
			{art}
			{file}
			{compact}
			{draggable}
			{onprevious}
			{onnext}
			{onplayedthrough}
			{place}
		/>
	{/snippet}
</MediaStage>
