<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'MarkedText',
		category: 'primitive',
		role: 'a name with the letters somebody typed picked out',
		basis: 'own',
		states: ['default']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no behaviour here at all. */

	import { marks } from '$lib/search/search-marks';

	interface Props {
		text: string;
		typed: string;
	}

	let { text, typed }: Props = $props();
</script>

{#each marks(text, typed) as part, at (at)}{#if part.hit}<b class="hit">
			{part.text}
		</b>{:else}{part.text}{/if}{/each}

<style>
	.hit {
		font-weight: 700;
		color: var(--sift-accent-text);
	}
</style>
