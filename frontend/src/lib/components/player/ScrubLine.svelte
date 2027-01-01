<script lang="ts">
	import { lengthClock, playheadClock } from '$lib/shell/duration';
	import type { SpriteSheet } from '$lib/player/trickplay';
	import Scrubber from './Scrubber.svelte';

	interface Props {
		position: number;
		duration: number;
		sheet?: SpriteSheet | null;
		sheetUrl?: string | null;
		replays?: readonly number[] | null;
		pointA?: number | null;
		pointB?: number | null;
		onseek: (seconds: number) => void;
		onmark?: (which: 'a' | 'b', seconds: number) => void;
		label?: string;
		disabled?: boolean;
		why?: string;
		timed?: boolean;
		keepRoom?: boolean;
		keepHeight?: boolean;
	}

	let {
		position,
		duration,
		sheet = null,
		sheetUrl = null,
		replays = null,
		pointA = null,
		pointB = null,
		onseek,
		onmark,
		label = 'Position',
		disabled = false,
		why = '',
		timed = true,
		keepRoom = false,
		keepHeight = false
	}: Props = $props();

	const clocks = $derived(timed || keepRoom);
</script>

<div class="scrub-line" class:clocked={clocks} class:steady={keepHeight && !clocks}>
	{#if clocks}
		<span class="time start" class:held-room={keepRoom} aria-hidden="true">
			{#if timed}<span class="reading">{playheadClock(position, duration)}</span>{/if}
		</span>
	{/if}
	<Scrubber
		{position}
		{duration}
		{sheet}
		{sheetUrl}
		{replays}
		{pointA}
		{pointB}
		{onseek}
		{onmark}
		{disabled}
		{why}
		{label}
	/>
	{#if clocks}
		<span class="time end" class:held-room={keepRoom} aria-hidden="true">
			{#if timed}<span class="reading">{lengthClock(duration)}</span>{/if}
		</span>
	{/if}
</div>

<style>
	.scrub-line {
		display: grid;
		grid-template-columns: minmax(0, 1fr);
		align-items: center;
		column-gap: var(--space-3);
		min-inline-size: 0;
		padding-inline: var(--space-2);
	}

	.scrub-line.clocked {
		grid-template-columns: auto minmax(0, 1fr) auto;
	}

	.scrub-line.steady {
		font: var(--text-data);
		min-block-size: 1lh;
	}

	.time {
		font: var(--text-data);
		color: var(--sift-ink-2);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}

	.time.start {
		text-align: start;
	}

	.time.end {
		text-align: end;
	}

	.time.held-room {
		display: inline-grid;
	}

	.time.held-room::before {
		content: '00:00';
		visibility: hidden;
		grid-area: 1 / 1;
	}

	.time.held-room > .reading {
		grid-area: 1 / 1;
	}

	.time.end.held-room > .reading {
		justify-self: end;
	}
</style>
