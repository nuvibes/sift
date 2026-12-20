<script lang="ts" module>
	/** His words, exactly: what an empty cell says. */
	export const CHOOSE_WORDS = 'Choose what plays here';
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: this reads one Theater cell and its wall. What it is made of (`Pressable`)
	   is on the gallery. */

	/* DRESSED BY: .say-press (CellView styles the press over the whole cell) */

	/*
	 * What a cell says while it has nothing on screen to play, over the whole cell, which is the press:
	 * an empty cell opens the filter panel on itself; any other state chooses the cell.
	 */
	import { Pressable } from '$lib/components/common';
	import { nothingYet } from '$lib/shell/nothing-yet';
	import { session } from '$lib/shell/session.svelte';
	import type { Cell } from '$lib/theater/cell.svelte';
	import type { Wall } from '$lib/theater/wall.svelte';

	interface Props {
		wall: Wall;
		cell: Cell;
		/** Which cell this is, from one. */
		number: number;
		/** Open the filter panel on this cell. */
		onchoose: () => void;
		onpress: () => void;
		onpressTwice: () => void;
	}

	let { wall, cell, number, onchoose, onpress, onpressTwice }: Props = $props();

	/* An empty cell while the wall opens is busy, not unchosen (`Wall.opening`); on a wall waiting
	   for a start the opening state speaks for every cell. */
	const empty = $derived(cell.state === 'empty' && !wall.opening);
</script>

{#if empty && !wall.waiting}
	<Pressable
		class="say-press"
		feedback="none"
		radius="sm"
		aria-label="{CHOOSE_WORDS}, cell {number}"
		onclick={() => {
			onpress();
			onchoose();
		}}
	>
		<span class="say">{CHOOSE_WORDS}</span>
	</Pressable>
{:else if !empty && cell.state !== 'ready'}
	<Pressable
		class="say-press"
		feedback="none"
		radius="sm"
		onclick={onpress}
		ondblclick={onpressTwice}
	>
		<span class="say">
			{#if cell.state === 'loading' || cell.state === 'empty'}
				Finding something to play&hellip;
			{:else if cell.state === 'waiting'}
				Waiting for the converter — this install converts one file at a time.
			{:else if cell.state === 'stopped'}
				Stopped at the end.
			{:else if cell.state === 'nothing_here' && cell.unreachable}
				Sift can't reach the files this cell found. A drive may not be mounted, or a folder may have
				moved.
			{:else if cell.state === 'nothing_here' && !cell.source.trim()}
				<!-- Set to everything: the cell's setting is not what left it empty. -->
				{nothingYet(session.isAdmin)}
			{:else if cell.state === 'nothing_here'}
				Nothing here matches what this cell is set to.
			{:else}
				{cell.problem ?? "That file couldn't be played."}
			{/if}
		</span>
	</Pressable>
{/if}

<style>
	/* The press is placed over the whole cell by the cell (`CellView`); the sentence keeps the type
	   and the fade. */
	.say {
		animation: appear var(--dur-fast) var(--ease);
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body);
		text-align: center;
	}
</style>
