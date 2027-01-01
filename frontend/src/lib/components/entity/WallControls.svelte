<script lang="ts">
	/* NOT ON THE GALLERY: it is two primitives the gallery already draws, a `NarrowBox` at its page-header size and a `Button`, arranged into one row. */
	import Button from '$lib/components/common/Button.svelte';
	import NarrowBox from '$lib/components/common/NarrowBox.svelte';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { boxWords } from './wall-box';
	import { worthAsking } from '$lib/search/search.svelte';

	interface Props {
		noun: string;
		plural: string;
		term: string;
		oninput?: () => void;
		onsettled?: (typed: string) => void;
		onadd?: () => void;
		maxlength?: number;
	}

	let {
		noun,
		plural,
		term = $bindable(),
		oninput,
		onsettled,
		onadd,
		maxlength = 120
	}: Props = $props();

	const SETTLE_MS = 180;
	let settling: ReturnType<typeof setTimeout> | null = null;

	function typed() {
		oninput?.();
		if (!onsettled) return;
		if (settling) clearTimeout(settling);
		settling = null;
		const words = term;
		if (!worthAsking(words)) return;
		settling = setTimeout(() => {
			if (term === words) onsettled?.(words.trim());
		}, SETTLE_MS);
	}

	function entered(event: KeyboardEvent): void {
		if (event.key !== 'Enter' || !onsettled) return;
		if (settling) clearTimeout(settling);
		settling = null;
		onsettled(term.trim());
	}

	$effect(() => () => {
		if (settling) clearTimeout(settling);
	});

	const mine = Symbol('wall-box');
	$effect(() => screenBar.claimOwnBox(mine));

	let row = $state<HTMLElement | null>(null);
	let room = $state(0);
	let widthOf = $state((text: string) => text.length);
	const placeholder = $derived(boxWords(plural, room, widthOf));
	$effect(() => {
		const box = row?.querySelector('input');
		if (!box || typeof ResizeObserver === 'undefined') return;
		let pen: CanvasRenderingContext2D | null = null;
		const measure = () => {
			if (box.clientWidth === 0) return;
			pen ??= document.createElement('canvas').getContext('2d');
			if (!pen) return;
			const style = getComputedStyle(box);
			const font = style.font;
			const held = pen;
			widthOf = (text) => {
				held.font = font;
				return held.measureText(text).width;
			};
			room =
				box.clientWidth - parseFloat(style.paddingInlineStart) - parseFloat(style.paddingInlineEnd);
		};
		measure();
		const observer = new ResizeObserver(measure);
		observer.observe(box);
		return () => observer.disconnect();
	});
</script>

<div class="wall-controls" bind:this={row}>
	<NarrowBox
		class="find"
		size="medium"
		label="Search {plural}"
		{placeholder}
		bind:value={term}
		oninput={typed}
		onkeydown={entered}
		{maxlength}
	/>
	{#if onadd}
		<Button tone="primary" icon="add" onclick={onadd}>Add {noun}</Button>
	{/if}
</div>

<style>
	.wall-controls {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.wall-controls :global(.find) {
		inline-size: auto;
		min-inline-size: var(--tab-box-floor);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.wall-controls {
			flex: 1 1 100%;
			min-inline-size: 0;
		}

		.wall-controls :global(.find) {
			flex: 1 1 0%;
			min-inline-size: 0;
		}

		.wall-controls > :global(button) {
			flex: none;
		}
	}
</style>
