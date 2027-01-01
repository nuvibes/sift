<script lang="ts">
	/* NOT ON THE GALLERY: a photograph or a GIF on a Theater cell, drawn by the player's own `StillView`. */
	import StillView from '$lib/components/player/StillView.svelte';
	import { setStage } from '$lib/components/player/stage.svelte';
	import { endsAfter } from '$lib/theater/rest';

	interface Props {
		id: string;
		mediaType: string;
		held: boolean;
		rest: number | null;
		onshown: (size: { width: number; height: number }) => void;
		onrested: () => Promise<void>;
		onfailed: () => void;
	}

	let { id, mediaType, held, rest, onshown, onrested, onfailed }: Props = $props();

	setStage({
		element: null,
		isFullscreen: false,
		showing: true,
		alone: false,
		toggleFullscreen: () => {},
		wake: () => {},
		hold: () => {},
		plays: () => {},
		aside: () => {},
		keep: () => {}
	});

	let box = $state<HTMLElement | null>(null);
	let drawn = $state<string | null>(null);
	const LOOK_MS = 2000;

	export function image(): HTMLImageElement | HTMLCanvasElement | null {
		return box?.querySelector<HTMLImageElement>(':is(img, canvas):not(.hidden)') ?? null;
	}

	$effect(() => {
		if (held) return;
		if (drawn === id) return rest === null ? undefined : endsAfter(rest, onrested);
		return endsAfter(LOOK_MS, () => {
			if (image() === null) onfailed();
		});
	});
</script>

<div class="cell-picture" bind:this={box}>
	<StillView
		{id}
		{mediaType}
		{held}
		compact
		onpicturesize={(size) => {
			drawn = id;
			onshown(size);
		}}
	/>
</div>

<style>
	.cell-picture {
		display: contents;
	}
</style>
