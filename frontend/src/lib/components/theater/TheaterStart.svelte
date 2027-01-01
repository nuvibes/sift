<script lang="ts" module>
	import { counted } from '$lib/entity/entity-counts';

	export const START_WORDS = 'Choose what to play in Theater.';

	export function selectedWords(count: number, loops = false): string {
		if (count !== 1) return `Play the ${counted(count)} files you selected`;
		return loops ? 'Play the Loop you selected' : 'Play the file you selected';
	}
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: this reads Theater's wall and starts it. */

	import { onMount } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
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

	const handed = $derived(showing.handed ?? []);

	onMount(() => {
		void presets.ensure();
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
