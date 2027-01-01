<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'DropOffer',
		category: 'surface',
		role: 'the whole-window offer to take something being dragged over it, saying where it will go',
		basis: 'own',
		states: ['shown']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: bits-ui has no such primitive: this is a sheet of colour and one sentence, with no behaviour of its own. */
	import { arrive } from '$lib/shell/motion.svelte';
	import TargetEdge from './TargetEdge.svelte';

	interface Props {
		shown: boolean;
		words: string;
	}

	let { shown, words }: Props = $props();
</script>

{#if shown}
	<div class="overlay" aria-hidden="true" transition:arrive={{ pace: 'fast' }}>
		<div class="frame">
			<TargetEdge radius="xl" />
			<p>{words}</p>
		</div>
	</div>
{/if}

<style>
	.overlay {
		position: fixed;
		inset: 0;
		z-index: var(--z-drop-overlay);
		display: grid;
		place-items: center;
		background: var(--sift-drop-veil);
		pointer-events: none;
	}

	.frame {
		position: absolute;
		inset: 0;
		display: grid;
		place-items: center;
		border-radius: var(--radius-xl);
		background: var(--sift-accent-wash);
	}

	p {
		margin: 0;
		padding: var(--space-3) var(--space-5);
		border-radius: var(--radius-lg);
		background: var(--sift-scrim);
		color: var(--foreground);
		font: var(--text-display);
		letter-spacing: var(--tracking-display);
		text-align: center;
	}

	:global(:root[data-window='overlaid']) .frame {
		border-start-end-radius: 0;
	}
</style>
