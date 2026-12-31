<script lang="ts" module>
	import { counted } from '$lib/entity/entity-counts';

	/** The one sentence the wall says while nothing is chosen. */
	export const START_WORDS = 'Choose what to play in Theater.';

	/** The selected files' start, counted; one Loop is named as what it is. */
	export function selectedWords(count: number, loops = false): string {
		if (count !== 1) return `Play the ${counted(count)} files you selected`;
		return loops ? 'Play the Loop you selected' : 'Play the file you selected';
	}
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: this reads Theater's wall and starts it. What it is made of (`Button`) is
	   on the gallery. */

	/*
	 * A wall opened with nothing chosen: one sentence and its starts, centred where the cells will
	 * be. Not a dialog, so the bar and the filter panel stay in reach; a start that has nothing to
	 * offer is absent, never greyed.
	 */
	import { onMount } from 'svelte';
	import { Button } from '$lib/components/common';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { arrive } from '$lib/shell/motion.svelte';
	import { guide } from '$lib/tips/guide.svelte';
	import { presets } from '$lib/theater/presets.svelte';
	import { showing, type Wall } from '$lib/theater/wall.svelte';

	interface Props {
		wall: Wall;
	}

	let { wall }: Props = $props();

	/* What was last handed over this visit (Open in Theater), offered again once the wall is empty. */
	const handed = $derived(showing.handed ?? []);

	onMount(() => {
		void presets.ensure();
		// The tour is for the moment the wall is new to somebody, and an admin's.
		if (session.isAdmin) void guide.offer('tour.theater');
	});
</script>

<div class="start" transition:arrive={{ pace: 'base', y: 8 }}>
	<p>{START_WORDS}</p>
	<div class="starts" data-tip="theater-start">
		<Button tone="primary" icon="play_arrow" onclick={() => void wall.drawAtRandom()}>
			Play random files
		</Button>
		{#if handed.length > 0}
			<Button tone="secondary" icon="play_arrow" onclick={() => wall.playList(handed)}>
				{selectedWords(handed.length, handed[0].kind === 'loop')}
			</Button>
		{/if}
		{#if presets.items.length > 0}
			<Button tone="secondary" onclick={() => screenBar.show('presets')}>
				Open a Saved Layout
			</Button>
		{/if}
	</div>
</div>

<style>
	/* Over the wall's whole area and centred in it, taking the pointer only where it draws. */
	.start {
		position: absolute;
		inset: 0;
		z-index: 2;
		display: grid;
		place-content: center;
		justify-items: center;
		gap: var(--space-4);
		padding: var(--space-5);
		pointer-events: none;
		text-align: center;
	}

	p {
		margin: 0;
		color: var(--sift-ink);
		font: var(--text-display);
		letter-spacing: var(--tracking-display);
	}

	.starts {
		display: flex;
		flex-wrap: wrap;
		justify-content: center;
		gap: var(--space-2);
		pointer-events: auto;
	}
</style>
