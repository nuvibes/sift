<script module lang="ts">
	const LEAST_FOR_THE_CONTROLS = 400;
	const LEADING_EDGE = 44 + 4 + 18;
	const THE_BAR_ITSELF = 24 + 12 + 2;
	const CLEAR_OF_THE_EDGES = 32;

	export const LEAST_FOR_THE_BAR =
		LEAST_FOR_THE_CONTROLS + LEADING_EDGE + THE_BAR_ITSELF + CLEAR_OF_THE_EDGES;
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: this reads Theater's wall and drives it. */

	import Button from '$lib/components/common/Button.svelte';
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
		quiet?: boolean;
		tall?: number;
		wide?: number;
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

	const chosen = $derived(Math.min(wall.focused, wall.cells.length - 1));
	const cell = $derived(wall.cells[chosen]);

	$effect(() => {
		if (!up || quiet) wall.aiming = null;
	});

	const controlled = $derived(
		screenOffer.wallControlled ? controlledWords(screenOffer.controlledBy) : ''
	);
</script>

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

{#snippet controlledMark()}
	<span class="controlled">
		<Tooltip label={controlled} placement="top">
			<Icon name="settings_remote" size={18} label={controlled} />
		</Tooltip>
	</span>
{/snippet}

{#snippet picker(_beside: number)}
	<div class="picker" role="group" aria-label="Which cell to control">
		{#if controlled}{@render controlledMark()}{/if}
		<Tooltip label={ACTS.everyCell} placement="top" shortcut={keyOf('everyCell', 'theater')}>
			<Button
				tone="ghost"
				class="pick {wall.everyCell ? 'on' : ''}"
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
	.picker :global(.pick) {
		inline-size: 44px;
		padding-inline: 0;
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

	.picker :global(.pick.on) {
		border: 1px solid var(--sift-accent);
		background: var(--sift-accent-bg);
		color: var(--sift-accent-text);
	}
</style>
