<script lang="ts" module>
	export const CHOOSE_WORDS = 'Choose what plays here';
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: this reads one Theater cell and its wall. */

	/* DRESSED BY: .say-press (CellView styles the press over the whole cell) */

	import Pressable from '$lib/components/common/Pressable.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { GONE_SAYS } from '$lib/grid/tile-marks.svelte';
	import { nothingYet } from '$lib/shell/nothing-yet';
	import { session } from '$lib/shell/session.svelte';
	import type { Cell } from '$lib/theater/cell.svelte';
	import type { Wall } from '$lib/theater/wall.svelte';

	interface Props {
		wall: Wall;
		cell: Cell;
		number: number;
		onchoose: () => void;
		onpress: () => void;
		onpressTwice: () => void;
	}

	let { wall, cell, number, onchoose, onpress, onpressTwice }: Props = $props();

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
				Waiting to transcode this file. Sift transcodes one file at a time.
			{:else if cell.state === 'failed' && cell.unreachable}
				<span class="out-of-reach"><Icon name="unknown_document" size={16} />{GONE_SAYS}</span>
			{:else if cell.unreachable}
				Sift can't find this cell's files. They may have been moved, or their drive may not be
				connected.
			{:else if cell.state === 'stopped'}
				Stopped at the end.
			{:else if cell.state === 'nothing_here' && !cell.source.trim()}
				{nothingYet(session.isAdmin)}
			{:else if cell.state === 'nothing_here' && cell.refusal}
				{cell.refusal}
			{:else if cell.state === 'nothing_here'}
				No files match this cell's filters.
			{:else}
				{cell.problem ?? "Sift couldn't play this file."}
			{/if}
		</span>
	</Pressable>
{/if}

<style>
	.say {
		animation: appear var(--dur-fast) var(--ease);
		margin: 0;
		color: var(--sift-ink);
		font: var(--text-body);
		text-align: center;
	}

	.out-of-reach {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
	}
</style>
