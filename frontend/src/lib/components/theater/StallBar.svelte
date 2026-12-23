<script module lang="ts">
	/* The least room the bar is worth drawing in, as the sum of its parts. */

	const LEAST_FOR_THE_CONTROLS = 400;
	/** All (44), and the mark of a phone driving the wall (18) a `--space-1` after it. */
	const LEADING_EDGE = 44 + 4 + 18;
	const THE_BAR_ITSELF = 24 + 12 + 2;
	/** `--space-8`, doubled. */
	const CLEAR_OF_THE_EDGES = 32;

	export const LEAST_FOR_THE_BAR =
		LEAST_FOR_THE_CONTROLS + LEADING_EDGE + THE_BAR_ITSELF + CLEAR_OF_THE_EDGES;
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: this reads Theater's wall and drives it. A second live copy would be a
	   second bar acting on the same cells, which is the app drawn twice. Everything it is MADE of
	   (the bar, the buttons, the player bar) is on the gallery. */

	/*
	 * One bar for the whole wall while the window is filled; the cells draw no chrome then. All, at
	 * its head, sends every control to the whole wall.
	 */
	import { Button } from '$lib/components/common';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { ACTS, keyOf } from '$lib/player/acts';
	import StageBar from './StageBar.svelte';
	import CellControls from './CellControls.svelte';
	import { aims } from '$lib/theater/aim';
	import Icon from '$lib/components/Icon.svelte';
	import { controlledWords, screenOffer } from '$lib/remote/offer.svelte';
	import type { Wall } from '$lib/theater/wall.svelte';

	interface Props {
		wall: Wall;
		up: boolean;
		/** Handed in: only the thing drawing a wall knows which clock applies (`TheaterWall`). */
		quiet?: boolean;
		tall?: number;
		wide?: number;
		/** The Audio player standing at one end (`$lib/theater/beside`). */
		aside?: number;
		asideAt?: 'start' | 'end';
	}

	let {
		wall,
		up,
		quiet = false,
		tall = $bindable(0),
		wide = $bindable(0),
		aside = 0,
		asideAt = 'start'
	}: Props = $props();

	/* The cell the keyboard is on: one answer, not a second selection. */
	const chosen = $derived(Math.min(wall.focused, wall.cells.length - 1));
	const cell = $derived(wall.cells[chosen]);

	/* No wash survives the bar going, faded included. */
	$effect(() => {
		if (!up || quiet) wall.aiming = null;
	});

	const controlled = $derived(
		screenOffer.wallControlled ? controlledWords(screenOffer.controlledBy) : ''
	);
</script>

<!-- Quiet on the one clock a filled screen runs (`stage.barHidden`). -->
<StageBar
	open={up && cell !== undefined}
	{quiet}
	bind:tall
	bind:wide
	{aside}
	{asideAt}
	label="The wall's controls"
>
	{#if cell}
		<CellControls
			{wall}
			{cell}
			index={chosen}
			position={cell.position}
			duration={cell.duration}
			onseek={(seconds) => cell.seek?.(seconds)}
			filled
			{picker}
		/>
	{/if}
</StageBar>

<!-- A phone is driving this wall: a mark, not a button. -->
{#snippet controlledMark()}
	<span class="controlled">
		<Tooltip label={controlled} placement="top">
			<Icon name="settings_remote" size={18} label={controlled} />
		</Tooltip>
	</span>
{/snippet}

<!-- Under the timeline, which is reached for constantly. A cell's number is on the cell, while
     it is pointed at, so the bar holds only All. -->
{#snippet picker(_beside: number)}
	<div class="picker" role="group" aria-label="Which cell to control">
		{#if controlled}{@render controlledMark()}{/if}
		<!-- All, a SELECTION: every verb on the bar then lands on the whole wall; pressed again, the
		     bar goes back to the chosen cell. A fixed word. -->
		<Tooltip label={ACTS.everyCell} placement="top" shortcut={keyOf('everyCell', 'theater')}>
			<Button
				tone="ghost"
				class="pick every {wall.everyCell ? 'on' : ''}"
				data-tip="theater-all"
				pressed={wall.everyCell}
				aria-label="Controls for all cells"
				{...aims(wall, 'every')}
				onclick={() => (wall.everyCell ? wall.chooseByNumber(chosen) : wall.focusEvery())}
			>
				All
			</Button>
		</Tooltip>
	</div>
{/snippet}

<style>
	/* Square whatever the digit; `:global` for the shared button. */
	.picker :global(.pick) {
		min-inline-size: var(--inner-box);
		inline-size: var(--inner-box);
		block-size: var(--inner-box);
		padding-inline: 0;
		font-variant-numeric: tabular-nums;
	}

	.picker {
		display: flex;
		flex: none;
		align-items: center;
		gap: var(--space-1);
	}

	.controlled {
		display: inline-flex;
		color: var(--sift-accent-text);
	}

	.picker :global(.pick.every) {
		min-inline-size: 44px;
		inline-size: 44px;
	}

	/*
	 * The selected ground (`--sift-accent-bg`), opaque, since a wash takes the colour of the frame
	 * behind.
	 */
	.picker :global(.pick.on) {
		border: 1px solid var(--sift-accent);
		background: var(--sift-accent-bg);
		color: var(--sift-accent-text);
	}
</style>
