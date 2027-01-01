<script lang="ts">
	import { untrack, type Snippet } from 'svelte';
	import CropStage from '$lib/components/edit/CropStage.svelte';
	import {
		COVER_RATIO,
		atLeast,
		boxOf,
		coverSpace,
		opening,
		windowOf,
		type Frame
	} from '$lib/entity/cover-frame';
	import type { Box } from '$lib/edit/geometry';

	interface Props {
		frame?: Frame | null;
		src?: string;
		picture?: Snippet<[{ width: number; height: number }]>;
		aspect?: number;
		ratio?: number;
		onmeasured?: (aspect: number) => void;
	}

	let {
		frame = $bindable(null),
		src,
		picture: drawn,
		aspect: given,
		ratio = COVER_RATIO,
		onmeasured
	}: Props = $props();

	let measured = $state<number | null>(null);
	const aspect = $derived(given ?? measured);
	const space = $derived(aspect ? coverSpace(aspect) : null);

	let shapedFor: number | null = null;
	$effect(() => {
		if (!aspect || aspect === shapedFor) return;
		shapedFor = aspect;
		onmeasured?.(aspect);
		frame = opening(
			untrack(() => frame),
			aspect,
			ratio
		);
	});

	function readBox(): Box {
		return frame && space ? boxOf(frame, space) : { left: 0, top: 0, width: 0, height: 0 };
	}

	function writeBox(next: Box): void {
		if (!frame || !space || !aspect) return;
		frame = atLeast(windowOf(next, space), frame, aspect, ratio);
	}

	function measure(event: Event) {
		const image = event.currentTarget as HTMLImageElement;
		if (image.naturalWidth > 0 && image.naturalHeight > 0) {
			measured = image.naturalWidth / image.naturalHeight;
		}
	}
</script>

<div class="framer">
	{#if src && !given}
		<img class="measure" {src} alt="" aria-hidden="true" onload={measure} />
	{/if}

	{#if space && frame}
		<CropStage frame={space} bind:box={readBox, writeBox} {ratio} called="frame">
			{#snippet picture(size)}
				{#if drawn}
					{@render drawn(size)}
				{:else if src}
					<img class="whole" {src} alt="" draggable="false" />
				{/if}
			{/snippet}
		</CropStage>
	{:else}
		<p class="quiet">Loading the picture.</p>
	{/if}
</div>

<style>
	.framer {
		display: grid;
		justify-items: center;
		gap: var(--space-3);
		inline-size: 100%;
	}

	.measure {
		position: absolute;
		inline-size: 0;
		block-size: 0;
		opacity: 0;
		pointer-events: none;
	}

	.whole {
		display: block;
		inline-size: 100%;
		block-size: 100%;
		object-fit: fill;
		pointer-events: none;
	}
</style>
