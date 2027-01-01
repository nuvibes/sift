<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Covered',
		category: 'primitive',
		role: 'a run of text painted over by a filled box the width of the text, so it is withheld from whoever is looking at the screen',
		basis: 'own',
		states: ['covered', 'shown']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: bits-ui has no such primitive: this is a filled box over text, shape and colour only. */
	import type { Snippet } from 'svelte';

	interface Props {
		shown?: boolean;
		children: Snippet;
	}

	let { shown = false, children }: Props = $props();
</script>

<span class="covered" class:shown>{@render children()}</span>

<style>
	.covered {
		position: relative;
		color: transparent;
		text-shadow: none;
		background: var(--sift-surface-3);
		border-radius: var(--radius-sm);
		mask-image: var(--frost-edge);
		mask-composite: intersect;
		user-select: none;
	}

	.covered::after {
		content: '';
		position: absolute;
		inset: 0;
		border-radius: inherit;
		background: var(--frost-line);
		filter: blur(var(--blur-veil));
		pointer-events: none;
	}

	.covered.shown {
		color: inherit;
		background: none;
		mask-image: none;
		user-select: text;
	}

	.covered.shown::after {
		content: none;
	}
</style>
