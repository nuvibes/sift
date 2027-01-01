<script lang="ts">
	/* WHY NOT SHARED: button: the two elements below are loop-point HANDLES on a timeline: a thumb you drag along a track, positioned by a custom property and moved by the arrow keys. */

	import ScrubPreview from './ScrubPreview.svelte';
	import ReplayCurve from './ReplayCurve.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Slider from '$lib/components/common/Slider.svelte';
	import { alongTrack, fractionAt, thumbWidth } from '$lib/components/common/slider';
	import { SKIP_SECONDS } from '$lib/player/skip';
	import { clock } from '$lib/shell/duration';
	import type { SpriteSheet } from '$lib/player/trickplay';

	interface Props {
		position: number;
		duration: number;
		sheet?: SpriteSheet | null;
		sheetUrl?: string | null;
		pointA?: number | null;
		pointB?: number | null;
		onseek: (seconds: number) => void;
		onmark?: (which: 'a' | 'b', seconds: number) => void;
		label?: string;
		disabled?: boolean;
		why?: string;
		replays?: readonly number[] | null;
	}

	let {
		position,
		duration,
		sheet = null,
		sheetUrl = null,
		pointA = null,
		pointB = null,
		onseek,
		onmark,
		label = 'Position',
		disabled = false,
		why = '',
		replays = null
	}: Props = $props();

	let track = $state<HTMLElement | null>(null);
	let previewAt = $state<number | null>(null);
	let previewX = $state(0);
	let dragging = $state<'a' | 'b' | null>(null);
	let attended = $state(false);

	const strip = $derived(sheet && sheetUrl ? sheet : null);

	const PREVIEW_WIDTH = 160;

	function alongBy(seconds: number): number {
		if (duration <= 0) return 0;
		return seconds >= duration ? 1 : seconds / span;
	}

	const STEP = 0.1;

	const span = $derived(duration > 0 ? Math.ceil(Math.round(duration * 1e6) / 1e5) / 10 : 0);

	const onTheTrack = $derived.by(() => {
		if (duration <= 0) return 0;
		if (position >= duration) return span;
		const stepped = Math.round(Math.max(position, 0) / STEP) * STEP;
		return Math.min(stepped, span);
	});

	function previewFrom(event: PointerEvent) {
		if (!strip || duration <= 0) return;
		if (!track) return;
		const box = track.getBoundingClientRect();
		if (box.width <= 0) return;
		const across = Math.min(Math.max(event.clientX - box.left, 0), box.width);
		previewAt = Math.min(duration, fractionAt(across, box.width, thumbWidth(track)) * span);
		previewX = Math.min(Math.max(across, PREVIEW_WIDTH / 2), box.width - PREVIEW_WIDTH / 2);
	}

	function endPreview() {
		previewAt = null;
		if (dragging === null) attended = false;
	}

	function secondsAt(event: PointerEvent): number | null {
		const box = track?.getBoundingClientRect();
		if (!box || box.width <= 0 || duration <= 0) return null;
		const across = Math.min(Math.max(event.clientX - box.left, 0), box.width);
		return Math.min(duration, (across / box.width) * span);
	}

	function grab(which: 'a' | 'b', event: PointerEvent) {
		if (!onmark) return;
		event.preventDefault();
		dragging = which;
		(event.currentTarget as HTMLElement).setPointerCapture(event.pointerId);
	}

	function dragMark(event: PointerEvent) {
		if (dragging === null || !onmark) return;
		const seconds = secondsAt(event);
		if (seconds === null) return;
		onmark(dragging, seconds);
	}

	function dropMark(event: PointerEvent) {
		if (dragging === null) return;
		(event.currentTarget as HTMLElement).releasePointerCapture?.(event.pointerId);
		dragging = null;
	}

	function stepBy(event: KeyboardEvent) {
		if (disabled || duration <= 0) return;
		const by =
			event.key === 'ArrowRight' || event.key === 'ArrowUp'
				? SKIP_SECONDS
				: event.key === 'ArrowLeft' || event.key === 'ArrowDown'
					? -SKIP_SECONDS
					: 0;
		if (by === 0) return;
		event.preventDefault();
		onseek(Math.min(duration, Math.max(0, position + by)));
	}

	function nudge(which: 'a' | 'b', event: KeyboardEvent) {
		if (!onmark) return;
		const from = which === 'a' ? pointA : pointB;
		if (from === null) return;
		if (event.key === 'ArrowLeft') {
			event.preventDefault();
			onmark(which, Math.max(0, from - 1));
		} else if (event.key === 'ArrowRight') {
			event.preventDefault();
			onmark(which, Math.min(duration, from + 1));
		}
	}
</script>

<!-- svelte-ignore a11y_no_static_element_interactions: the pointer handlers here only WATCH
     where the pointer is, to draw the frame above; everything that can be operated is the slider
     inside, which carries the whole keyboard on its own. -->
<div
	class="timeline"
	class:off={disabled}
	bind:this={track}
	onpointerenter={() => (attended = true)}
	onpointermove={previewFrom}
	onpointerdown={previewFrom}
	onpointerleave={endPreview}
	onpointercancel={endPreview}
	onfocusin={() => (attended = true)}
	onfocusout={() => (attended = false)}
	onkeydown={stepBy}
>
	{#if replays && replays.length > 0}
		<ReplayCurve heat={replays} showing={attended} />
	{/if}

	<Hint onlyWhy heading={label} sentence={why} stretch>
		<Slider
			{label}
			{disabled}
			min={0}
			max={span}
			step={STEP}
			value={onTheTrack}
			valueText={clock(position)}
			oninput={(seconds) => onseek(Math.min(seconds, duration))}
		/>
	</Hint>

	{#if strip && sheetUrl && previewAt !== null}
		<ScrubPreview
			sheet={strip}
			url={sheetUrl}
			seconds={previewAt}
			{duration}
			at={previewX}
			label={clock(previewAt)}
		/>
	{/if}

	{#if pointA !== null}
		<button
			type="button"
			class="marker start"
			style:--at={alongTrack(alongBy(pointA))}
			aria-label="Loop start, at {clock(pointA)}"
			onpointerdown={(event) => grab('a', event)}
			onpointermove={dragMark}
			onpointerup={dropMark}
			onpointercancel={dropMark}
			onkeydown={(event) => nudge('a', event)}
		></button>
	{/if}
	{#if pointB !== null}
		<button
			type="button"
			class="marker end"
			style:--at={alongTrack(alongBy(pointB))}
			aria-label="Loop end, at {clock(pointB)}"
			onpointerdown={(event) => grab('b', event)}
			onpointermove={dragMark}
			onpointerup={dropMark}
			onpointercancel={dropMark}
			onkeydown={(event) => nudge('b', event)}
		></button>
	{/if}
</div>

<style>
	.timeline {
		position: relative;
		display: flex;
		align-items: center;
		min-block-size: 14px;
	}

	.timeline.off {
		opacity: var(--disabled-opacity);
		--slider-thumb: 0px;
	}

	.marker {
		position: absolute;
		inset-block-start: 50%;
		inset-inline-start: var(--at, 0%);
		translate: -50% -50%;
		z-index: 3;
		inline-size: var(--space-2);
		block-size: 18px;
		padding: 0;
		border: 0;
		border-radius: var(--radius-sm);
		background: var(--sift-accent-text);
		cursor: ew-resize;
		touch-action: none;
	}

	.marker.start {
		border-start-end-radius: 0;
		border-end-end-radius: 0;
	}

	.marker.end {
		border-start-start-radius: 0;
		border-end-start-radius: 0;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.marker::after {
			content: '';
			position: absolute;
			inset-block: min(0px, calc((100% - var(--touch-target)) / 2));
			inset-inline: min(0px, calc((100% - var(--touch-target)) / 2));
		}
	}

	.marker:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}
</style>
