<script lang="ts">
	/* NOT ON THE GALLERY: it is drawn over a phone's joined wall while that wall moves, and says
	   nothing without one. */

	/*
	 * WHY NOT BITS-UI: its Slider takes a press anywhere on its track, and this track lies over the
	 * wall's own tiles, so only the thumb may be pressed. Kept from a screen reader: the position
	 * line at the wall's foot is the same jump, as a number.
	 */

	/* The thumb on the right edge of a phone's joined wall: dragged, it names a position, and let
	 * go it goes there. Drawn while the wall moves and a moment after. */
	import { untrack } from 'svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { counted } from '$lib/entity/entity-counts';

	interface Props {
		joined: boolean;
		/** What is on screen: its first position, counting from nought, and how many. */
		offset: number;
		shown: number;
		total: number;
		/** Go to the nth one, counting from one as the position line does. */
		onjump: (position: number) => void;
	}

	let { joined, offset, shown, total, onjump }: Props = $props();

	/** How long after the wall last moved the thumb stays. */
	const STAYS_MS = 1500;

	let track = $state<HTMLElement | null>(null);
	let moving = $state(false);
	/* How far down the finger holds it, and where it was let go until the wall is there. */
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

	/* How far the thumb can travel, and where its top is for a finger at `y`. */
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
				<span class="bubble">{counted(position)} of {counted(total)}</span>
			{/if}
			<span class="grip"><Icon name="drag_indicator" size={20} /></span>
		</div>
	</div>
{/if}

<style>
	/* Down the right edge of what scrolls, clear of the position line; only the thumb is pressed. */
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
		/* The finger moves the thumb, never the wall under it. */
		touch-action: none;
		user-select: none;
	}

	.grip {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		inline-size: var(--space-8);
		block-size: var(--space-10);
		border: 1px solid var(--border);
		border-inline-end: 0;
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

	/* Beside the finger, not under it. */
	.bubble {
		position: absolute;
		inset-inline-end: calc(100% + var(--space-2));
		padding: var(--space-2) var(--space-3);
		border: 1px solid var(--border);
		border-radius: var(--radius-full);
		background: var(--sift-surface-3);
		color: var(--sift-ink);
		box-shadow: var(--elev-2);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
</style>
