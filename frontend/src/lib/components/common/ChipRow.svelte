<script lang="ts" module>
	/* WHY NOT BITS-UI: bits-ui has no chip and therefore no row of them. */
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ChipRow',
		category: 'primitive',
		role: 'a wrapping row of chips with one gap, so no chip carries a margin',
		basis: 'own',
		states: ['default']
	} satisfies DesignEntry;

	export type ChipRowGap = 'tight' | 'normal';
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';

	interface Props {
		gap?: ChipRowGap;
		label?: string;
		children: Snippet;
	}

	let { gap = 'normal', label, children }: Props = $props();
</script>

<ul class="chip-row {gap}" aria-label={label}>
	{@render children()}
</ul>

<style>
	.chip-row {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.normal {
		gap: var(--space-2);
	}

	.tight {
		gap: var(--space-1);
	}
</style>
