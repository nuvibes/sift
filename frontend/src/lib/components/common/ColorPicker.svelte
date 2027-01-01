<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ColorPicker',
		category: 'control',
		role: 'a color chosen by eye: a square of one hue, a slider through the hues, and the hex it comes to',
		basis: 'composes:Slider,TextInput,Button',
		states: ['default', 'dragging', 'refused']
	} satisfies DesignEntry;

	export interface DerivedSwatch {
		name: string;
		colour: string;
	}
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: the library has no colour control, and the parts that HAVE behaviour worth borrowing are already primitives here (Slider, TextInput, Button); the square is two numbers. */

	import Button from './Button.svelte';
	import Tooltip from './Tooltip.svelte';
	import Slider from './Slider.svelte';
	import TextInput from './TextInput.svelte';
	import { copyText } from '$lib/shell/clipboard';
	import { hueColour, toHex, toHsv } from './hsv';

	interface Props {
		label: string;
		value: string;
		oninput: (colour: string) => void;
		onchange: (colour: string) => void;
		swatches?: DerivedSwatch[];
	}

	let { label, value, oninput, onchange, swatches = [] }: Props = $props();

	const KEY_STEP = 0.05;

	const COPIED_FOR = 2000;

	let hue = $state(0);
	let saturation = $state(0);
	let brightness = $state(0);

	let square = $state<HTMLElement | null>(null);

	let typed = $state('');
	let refused = $state(false);
	let copied = $state(false);

	const errorId = $props.id();

	const chosen = $derived(toHex({ hue, saturation, value: brightness }));

	$effect(() => {
		const parsed = toHsv(value);
		typed = value;
		refused = false;
		if (parsed === null) return;
		saturation = parsed.saturation;
		brightness = parsed.value;
		if (parsed.saturation > 0 && parsed.value > 0) hue = parsed.hue;
	});

	function say(settled: boolean): void {
		const colour = toHex({ hue, saturation, value: brightness });
		typed = colour;
		refused = false;
		oninput(colour);
		if (settled) onchange(colour);
	}

	function aimAt(event: PointerEvent): void {
		if (square === null) return;
		const box = square.getBoundingClientRect();
		if (box.width === 0 || box.height === 0) return;
		saturation = Math.min(1, Math.max(0, (event.clientX - box.left) / box.width));
		brightness = 1 - Math.min(1, Math.max(0, (event.clientY - box.top) / box.height));
	}

	function grab(event: PointerEvent): void {
		square?.setPointerCapture(event.pointerId);
		aimAt(event);
		say(false);
	}

	function drag(event: PointerEvent): void {
		if (square === null || !square.hasPointerCapture(event.pointerId)) return;
		aimAt(event);
		say(false);
	}

	function letGo(event: PointerEvent): void {
		if (square === null || !square.hasPointerCapture(event.pointerId)) return;
		square.releasePointerCapture(event.pointerId);
		say(true);
	}

	function byKey(event: KeyboardEvent): void {
		const across = event.key === 'ArrowRight' ? 1 : event.key === 'ArrowLeft' ? -1 : 0;
		const down = event.key === 'ArrowUp' ? 1 : event.key === 'ArrowDown' ? -1 : 0;
		if (across === 0 && down === 0) return;
		event.preventDefault();
		saturation = Math.min(1, Math.max(0, saturation + across * KEY_STEP));
		brightness = Math.min(1, Math.max(0, brightness + down * KEY_STEP));
		say(true);
	}

	function slideHue(next: number, settled: boolean): void {
		hue = next;
		say(settled);
	}

	const ERROR = 'Enter a color as # and six characters, using 0 to 9 and A to F.';

	function take(text: string): void {
		const parsed = toHsv(text.trim().toLowerCase());
		if (parsed === null) {
			refused = true;
			return;
		}
		saturation = parsed.saturation;
		brightness = parsed.value;
		if (parsed.saturation > 0 && parsed.value > 0) hue = parsed.hue;
		say(true);
	}

	async function copy(): Promise<void> {
		if (!(await copyText(chosen))) return;
		copied = true;
		setTimeout(() => (copied = false), COPIED_FOR);
	}
</script>

<div class="picker">
	<button
		bind:this={square}
		type="button"
		class="square"
		style:--hue={hueColour(hue)}
		aria-label="{label}: saturation and brightness. Use the arrow keys, or type a color in the box below."
		onpointerdown={grab}
		onpointermove={drag}
		onpointerup={letGo}
		onkeydown={byKey}
	>
		<span
			class="marker"
			style:--across="{saturation * 100}%"
			style:--down="{(1 - brightness) * 100}%"
			style:background-color={chosen}
		></span>
	</button>

	<Slider
		label="{label}: hue"
		value={hue}
		max={359}
		ground="var(--hue-spectrum)"
		valueText="{Math.round(hue)} degrees"
		oninput={(next) => slideHue(next, false)}
		onchange={(next) => slideHue(next, true)}
	/>

	<div class="entry">
		<TextInput
			value={typed}
			invalid={refused}
			aria-label="{label}: the color as a hex code"
			describedBy={refused ? errorId : undefined}
			spellcheck={false}
			autocapitalize="off"
			autocomplete="off"
			oninput={(event) => (typed = (event.currentTarget as HTMLInputElement).value)}
			onchange={(event) => take((event.currentTarget as HTMLInputElement).value)}
		/>
		<Tooltip label={copied ? 'Copied' : 'Copy the color'} staysOnPress>
			<Button
				tone="ghost"
				icon={copied ? 'check' : 'content_copy'}
				aria-label={copied ? 'Copied' : 'Copy the color'}
				onclick={() => void copy()}
			/>
		</Tooltip>
	</div>

	{#if refused}
		<p class="refused" id={errorId} role="alert">{ERROR}</p>
	{/if}

	{#if swatches.length > 0}
		<ul class="derived">
			{#each swatches as swatch (swatch.name)}
				<li class="derived-one">
					<span class="derived-dot" style:background-color={swatch.colour}></span>
					<span class="derived-name">{swatch.name}</span>
				</li>
			{/each}
		</ul>
	{/if}
</div>

<style>
	.picker {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.square {
		position: relative;
		inline-size: 100%;
		block-size: var(--colour-square);
		padding: 0;
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-md);
		background: var(--colour-square-wash), var(--hue);
		cursor: crosshair;
		touch-action: none;
	}

	.square:focus-visible {
		outline: none;
		border-color: transparent;
		box-shadow: var(--focus-ring);
	}

	.marker {
		position: absolute;
		--down: 0%;
		--across: 0%;
		inset-block-start: var(--down);
		inset-inline-start: var(--across);
		inline-size: var(--colour-marker);
		block-size: var(--colour-marker);
		border: 2px solid var(--sift-ink);
		border-radius: var(--radius-full);
		outline: 1px solid var(--sift-bg);
		transform: translate(-50%, -50%);
		pointer-events: none;
	}

	.entry {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.refused {
		margin: 0;
		color: var(--sift-bad-text);
		font: var(--text-body-sm);
	}

	.derived {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-3);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.derived-one {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
	}

	.derived-dot {
		inline-size: var(--space-3);
		block-size: var(--space-3);
		border: 1px solid var(--sift-line-strong);
		border-radius: var(--radius-full);
	}

	.derived-name {
		color: var(--sift-ink-3);
		font: var(--text-micro);
	}
</style>
