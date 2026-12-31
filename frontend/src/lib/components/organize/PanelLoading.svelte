<script lang="ts">
	/* A queue on its way: its cards, its faces or its rows, on the tracks each is drawn on. */
	import { CardSkeleton, Loading, RowSkeleton } from '$lib/components/common';
	import CardWall from './CardWall.svelte';

	let { of }: { of: 'cards' | 'faces' | 'rows' } = $props();

	const CARDS = Array.from({ length: 24 }, (_, at) => at);
	const FACES = Array.from({ length: 160 }, (_, at) => at);
</script>

<Loading>
	{#if of === 'cards'}
		<CardWall>
			{#each CARDS as at (at)}<li><CardSkeleton shape="faces" /></li>{/each}
		</CardWall>
	{:else if of === 'faces'}
		<div class="faces">
			{#each FACES as at (at)}<CardSkeleton shape="face" />{/each}
		</div>
	{:else}
		<RowSkeleton lead="mark" ends={['press']} rows={24} />
	{/if}
</Loading>

<style>
	.faces {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(7rem, 1fr));
		gap: var(--space-2);
	}
</style>
