<script lang="ts">
	/* NOT ON THE GALLERY: a photograph on a Theater cell, drawn by the player's own `StillView`. */
	/*
	 * What a cell adds to that view is an end: once the photograph is on screen it rests, and the cell
	 * is told it ended. A held cell does not rest, and gets the whole rest again when it is let go.
	 */
	import StillView from '$lib/components/player/StillView.svelte';
	import { setStage } from '$lib/components/player/stage.svelte';
	import { endsAfter } from '$lib/theater/rest';

	interface Props {
		id: string;
		held: boolean;
		/** How long it stays, or null where something else moves the cell on. */
		rest: number | null;
		onshown: (size: { width: number; height: number }) => void;
		onrested: () => Promise<void>;
		/** Neither the file nor Sift's copy of it could be drawn. */
		onfailed: () => void;
	}

	let { id, held, rest, onshown, onrested, onfailed }: Props = $props();

	/* No stage to the view: a double press on it would fill the screen with this cell alone, where a
	   press on a cell chooses it and a double press fills the screen with the wall. */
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
	/* Which file is on screen, and which one the browser refused at least once. */
	let drawn = $state<string | null>(null);
	let refused = $state<string | null>(null);

	/** The picture on screen, for a screenshot. */
	export function image(): HTMLImageElement | null {
		return box?.querySelector('img') ?? null;
	}

	$effect(() => {
		const onScreen = drawn === id;
		if (held || rest === null || !(onScreen || refused === id)) return;
		return endsAfter(rest, () => {
			if (onScreen) return onrested();
			// Still in its place, it is being drawn from Sift's copy; gone, the view has said why.
			if (image() === null) onfailed();
		});
	});
</script>

<div class="cell-picture" bind:this={box} onerrorcapture={() => (refused = id)}>
	<StillView
		{id}
		compact
		onpicturesize={(size) => {
			drawn = id;
			onshown(size);
		}}
	/>
</div>

<style>
	/* The view's own elements are laid out by the stage, as they are in the player. */
	.cell-picture {
		display: contents;
	}
</style>
