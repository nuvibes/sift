<script lang="ts">
	/* A queue on its way: its cards, its questions, its faces or its rows, on the tracks each is drawn on. */
	import { CardSkeleton, Loading, Panel, RowSkeleton, Skeleton } from '$lib/components/common';
	import CardWall from './CardWall.svelte';

	interface Props {
		of: 'cards' | 'decisions' | 'faces' | 'groups' | 'rows';
		/** Each face has presses of its own under it. */
		pressed?: boolean;
	}

	let { of, pressed = false }: Props = $props();

	const CARDS = Array.from({ length: 24 }, (_, at) => at);
	const FACES = Array.from({ length: 160 }, (_, at) => at);
	/* Groups of copies: as many as fill a screen, two copies in each. */
	const GROUPS = Array.from({ length: 4 }, (_, at) => at);
</script>

<Loading>
	{#if of === 'cards' || of === 'decisions'}
		<CardWall>
			{#each CARDS as at (at)}
				<li><CardSkeleton shape={of === 'cards' ? 'faces' : 'decision'} /></li>
			{/each}
		</CardWall>
	{:else if of === 'faces'}
		<div class="faces">
			{#each FACES as at (at)}
				<CardSkeleton shape="face" more={pressed ? 'line' : undefined} />
			{/each}
		</div>
	{:else if of === 'groups'}
		<!-- A group of copies: what it is, each copy's picture over its name, place and size, then
		     the answers for the whole group. -->
		{#each GROUPS as at (at)}
			<div class="group" aria-hidden="true">
				<Panel edge={false}>
					<span class="bone kind"><Skeleton shape="block" fill /></span>
					<div class="copies">
						{#each [0, 1] as copy (copy)}
							<span class="copy">
								<span class="bone shot"><Skeleton shape="block" fill /></span>
								<Skeleton lines={5} />
								<span class="bone pick"><Skeleton shape="block" fill /></span>
							</span>
						{/each}
					</div>
					<span class="bone answers"><Skeleton shape="block" fill /></span>
				</Panel>
			</div>
		{/each}
	{:else}
		<RowSkeleton lead="mark" ends={['press']} rows={24} />
	{/if}
</Loading>

<style>
	.group {
		margin-block-end: var(--space-4);
	}

	.bone {
		display: block;
		border-radius: var(--radius-md);
	}

	.kind {
		inline-size: calc(2 * var(--space-12));
		block-size: var(--space-6);
	}

	.copies {
		display: flex;
		gap: var(--space-3);
	}

	.copy {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		inline-size: calc(3 * var(--space-12) + var(--space-4));
		font: var(--text-body-sm);
	}

	.shot {
		aspect-ratio: 1;
	}

	.pick {
		inline-size: 80%;
		block-size: var(--control-height);
	}

	.answers {
		align-self: center;
		inline-size: calc(5 * var(--space-12));
		block-size: var(--control-height);
	}

	.faces {
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(7rem, 1fr));
		gap: var(--space-2);
	}
</style>
