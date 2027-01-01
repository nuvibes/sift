<script lang="ts">
	/* NOT ON THE GALLERY: it is drawn over a phone's joined wall while that wall moves, and says nothing without one. */

	/* WHY NOT BITS-UI: its Slider takes a press anywhere on its track, and this track lies over the wall's own tiles, so only the thumb may be pressed. */

	import { untrack } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { counted } from '$lib/entity/entity-counts';

	interface Props {
		joined: boolean;
		offset: number;
		shown: number;
		total: number;
		onjump: (position: number) => void;
	}

	let { joined, offset, shown, total, onjump }: Props = $props();

	const STAYS_MS = 1500;

	let track = $state<HTMLElement | null>(null);
	let moving = $state(false);
	let held = $state<number | null>(null);
	let dragging = $state(false);
	let grip = 0;
	let hiding: ReturnType<typeof setTimeout> | undefined;

	const longer = $derived(joined && shown > 0 && total > shown);
	const down = $derived(held ?? Math.min(1, offset / Math.max(1, total - shown)));
	const position = $derived(Math.round(down * (total - 1)) + 1);

	function stay(): void {
		moving = true;
		clearTimeout(hiding);
		hiding = setTimeout(() => (moving = false), STAYS_MS);
	}

	let was: number | null = null;
	$effect(() => {
		const now = offset;
		untrack(() => {
			if (was !== null && was !== now) {
				if (!dragging) held = null;
				stay();
			}
			was = now;
		});
	});
	$effect(() => () => clearTimeout(hiding));

	function downAt(y: number, thumb: HTMLElement): number {
		const box = track?.getBoundingClientRect();
		const travel = (box?.height ?? 0) - thumb.getBoundingClientRect().height;
		if (!box || travel <= 0) return down;
		return Math.min(1, Math.max(0, (y - grip - box.top) / travel));
	}

	function take(event: PointerEvent & { currentTarget: HTMLElement }): void {
		event.preventDefault();
		event.currentTarget.setPointerCapture?.(event.pointerId);
		grip = event.clientY - event.currentTarget.getBoundingClientRect().top;
		held = down;
		dragging = true;
		clearTimeout(hiding);
	}

	function drag(event: PointerEvent & { currentTarget: HTMLElement }): void {
		if (dragging) held = downAt(event.clientY, event.currentTarget);
	}

	function drop(): void {
		if (!dragging) return;
		dragging = false;
		stay();
		onjump(position);
	}

	function leave(): void {
		dragging = false;
		held = null;
		stay();
	}
</script>

{#if longer && (moving || dragging)}
	<div class="track" aria-hidden="true" bind:this={track}>
		<div
			role="presentation"
			class="thumb"
			class:dragging
			style:inset-block-start="calc({down} * (100% - var(--touch-target)))"
			onpointerdown={take}
			onpointermove={drag}
			onpointerup={drop}
			onpointercancel={leave}
		>
			{#if dragging}
				<span class="bubble">
					<span class="place">{counted(position)} of {counted(total)}</span>
				</span>
			{/if}
			<span class="grip"><Icon name="drag_indicator" size={20} /></span>
		</div>
	</div>
{/if}

<style>
	.track {
		position: absolute;
		inset-block: var(--space-2) calc(var(--frame-footer, 0px) + var(--space-2));
		inset-inline-end: 0;
		inline-size: var(--touch-target);
		pointer-events: none;
	}

	.thumb {
		position: absolute;
		inset-inline-end: 0;
		display: flex;
		align-items: center;
		justify-content: flex-end;
		inline-size: var(--touch-target);
		block-size: var(--touch-target);
		pointer-events: auto;
		touch-action: none;
		user-select: none;
	}

	.grip {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		inline-size: var(--space-8);
		block-size: var(--space-10);
		border-start-start-radius: var(--radius-full);
		border-end-start-radius: var(--radius-full);
		background: var(--sift-surface-3);
		color: var(--sift-ink);
		box-shadow: var(--elev-2);
	}

	.dragging .grip {
		background: var(--sift-accent-bg);
		color: var(--sift-accent-text);
	}

	.bubble {
		position: absolute;
		inset-inline-end: calc(100% + var(--space-2));
		border-radius: var(--radius-full);
		background: var(--sift-surface-3);
		color: var(--sift-ink);
		box-shadow: var(--elev-2);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}

	.place {
		display: block;
		padding: var(--space-2) var(--space-3);
	}
</style>
