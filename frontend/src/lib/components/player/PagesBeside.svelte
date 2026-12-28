<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'PagesBeside',
		category: 'composition',
		role: 'the files either side of the one on a phone stage, carried in by the finger',
		basis: 'own',
		states: ['beside', 'covering']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: pictures standing beside a picture; the finger is `swipeBetween`'s. */
	import { thumbUrl } from '$lib/entity/art';
	import { arrive } from '$lib/shell/motion.svelte';
	import type { Pages } from './pages.svelte';

	interface Props {
		pages: Pages;
		beside: Parameters<Pages['drawn']>[0];
		/** The picture on the stage is up, so its neighbours may be asked for without queueing first. */
		up: boolean;
	}

	let { pages, beside, up }: Props = $props();

	const near = $derived(up || pages.carry !== null);
</script>

<div class="pages" aria-hidden="true">
	{#each pages.drawn(beside) as one (one.id)}
		<div class="page {one.place}" out:arrive={{ pace: 'fast' }}>
			{#if one.id !== null}
				<img src={near || one.place === 'here' ? thumbUrl({ id: one.id }) : undefined} alt="" />
			{/if}
		</div>
	{/each}
</div>

<style>
	/* Over the picture and what is said in its place, under the controls. */
	.pages {
		position: absolute;
		inset: 0;
		z-index: 2;
		pointer-events: none;
	}

	.page {
		position: absolute;
		inset: 0;
		background: var(--sift-bg);
		transform: var(--carry, none);
		transition: var(--carry-glide, none);
	}

	.page.next {
		translate: 100% 0;
	}

	.page.previous {
		translate: -100% 0;
	}
</style>
