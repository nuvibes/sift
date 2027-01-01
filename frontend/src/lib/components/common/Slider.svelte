<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Slider',
		category: 'control',
		role: 'one value slid along a track',
		basis: 'site:<input type=range>',
		states: ['default', 'spectrum', 'disabled']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import { alongTrack } from './slider';
	/* WHY NOT BITS-UI: a range input is already a slider. */

	// quirk: A browser drops a whole selector list that holds one pseudo-element it does not know

	interface Props {
		value: number;
		min?: number;
		max?: number;
		step?: number;
		label: string;
		valueText?: string;
		id?: string;
		describedBy?: string;
		disabled?: boolean;
		vertical?: boolean;
		class?: string;
		ground?: string;
		oninput: (value: number) => void;
		onchange?: (value: number) => void;
	}

	let {
		value,
		min = 0,
		max = 100,
		step = 1,
		label,
		valueText,
		id,
		describedBy,
		disabled = false,
		vertical = false,
		class: extra = '',
		ground,
		oninput,
		onchange
	}: Props = $props();

	const snapped = $derived(
		step > 0 ? Math.min(max, min + Math.round((value - min) / step) * step) : value
	);
	const level = $derived(max > min ? (snapped - min) / (max - min) : 0);
</script>

<input
	{id}
	type="range"
	class="slider {extra}"
	class:vertical
	class:spectrum={ground !== undefined}
	style:--ground={ground}
	{min}
	{max}
	{step}
	{value}
	{disabled}
	style:--at={alongTrack(level)}
	aria-label={label}
	aria-valuetext={valueText}
	aria-describedby={describedBy}
	oninput={(event) => oninput(Number(event.currentTarget.value))}
	onchange={(event) => onchange?.(Number(event.currentTarget.value))}
/>

<style>
	.slider {
		--track: var(--slider-track);
		--thumb: var(--slider-thumb);
		--ground: var(--sift-surface-4);
		inline-size: 100%;
		block-size: var(--space-4);
		margin: 0;
		appearance: none;
		background: none;
		cursor: pointer;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.slider:not(.vertical) {
			block-size: var(--touch-target);
		}
	}

	.slider.vertical {
		writing-mode: vertical-lr;
		direction: rtl;
		width: var(--space-4);
		height: 100%;
	}

	.slider:disabled {
		cursor: not-allowed;
	}

	.slider::-webkit-slider-runnable-track {
		block-size: var(--track);
		border-radius: var(--radius-full);
		background:
			linear-gradient(to right, var(--sift-accent) var(--at), transparent var(--at)), var(--ground);
		transition: block-size var(--dur-instant) var(--ease);
	}

	.slider.vertical::-webkit-slider-runnable-track {
		width: var(--track);
		height: 100%;
		background:
			linear-gradient(to top, var(--sift-accent) var(--at), transparent var(--at)), var(--ground);
		transition: width var(--dur-instant) var(--ease);
	}

	.slider::-moz-range-track {
		block-size: var(--track);
		border-radius: var(--radius-full);
		background: var(--ground);
		transition: block-size var(--dur-instant) var(--ease);
	}

	.slider::-moz-range-progress {
		block-size: var(--track);
		border-radius: var(--radius-full);
		background: var(--sift-accent);
	}

	.slider.spectrum::-webkit-slider-runnable-track {
		background: var(--ground);
	}

	.slider.spectrum::-moz-range-progress {
		background: transparent;
	}

	.slider.vertical::-moz-range-track,
	.slider.vertical::-moz-range-progress {
		width: var(--track);
		height: 100%;
	}

	.slider:hover:not(:disabled),
	.slider:focus-visible {
		--track: 6px;
	}

	.slider:hover:not(:disabled)::-webkit-slider-runnable-track,
	.slider:focus-visible::-webkit-slider-runnable-track {
		block-size: var(--track);
	}

	.slider.vertical:hover:not(:disabled)::-webkit-slider-runnable-track,
	.slider.vertical:focus-visible::-webkit-slider-runnable-track {
		width: var(--track);
	}

	.slider:hover:not(:disabled)::-moz-range-track,
	.slider:focus-visible::-moz-range-track {
		block-size: var(--track);
	}

	.slider::-webkit-slider-thumb {
		appearance: none;
		inline-size: var(--thumb);
		block-size: var(--thumb);
		border: 0;
		border-radius: 50%;
		background: var(--sift-ink);
		box-shadow: var(--elev-1);
		margin-block-start: calc((var(--track) - var(--thumb)) / 2);
		transition:
			scale var(--dur-instant) var(--ease),
			margin var(--dur-instant) var(--ease);
	}

	.slider.vertical::-webkit-slider-thumb {
		margin-top: 0;
		margin-left: calc((var(--track) - var(--thumb)) / 2);
	}

	.slider:hover:not(:disabled)::-webkit-slider-thumb {
		scale: 1.25;
	}

	.slider::-moz-range-thumb {
		inline-size: var(--thumb);
		block-size: var(--thumb);
		border: 0;
		border-radius: 50%;
		background: var(--sift-ink);
		box-shadow: var(--elev-1);
	}

	.slider:focus-visible {
		outline: none;
	}

	.slider:focus-visible::-webkit-slider-thumb {
		box-shadow: var(--focus-ring);
	}

	.slider:focus-visible::-moz-range-thumb {
		box-shadow: var(--focus-ring);
	}

	:global(:root[data-motion='reduce']) .slider::-webkit-slider-runnable-track,
	:global(:root[data-motion='reduce']) .slider::-webkit-slider-thumb,
	:global(:root[data-motion='reduce']) .slider::-moz-range-track {
		transition: none;
	}
</style>
