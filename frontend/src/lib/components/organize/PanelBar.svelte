<script lang="ts">
	/* WHY NOT BITS-UI: there is no toolbar surface in it. This is a strip with a border; what sits in
	   it (selects, buttons, a sentence) is the library's already. */
	/*
	 * The band of controls over an Organize wall: the dials, the sentence about the whole queue, and
	 * the one press that settles the page.
	 *
	 * Under the shared header and above the cards, on every wall that has controls of its own. Two
	 * walls drawing their controls two ways, at two heights, read as two kinds of screen. One
	 * strip, and a wall that has nothing to put in it draws none.
	 *
	 * Wraps rather than scrolls: at a narrow width the dials fold under the sentence, which is the
	 * same thing the header's tabs do.
	 */
	import type { Snippet } from 'svelte';

	import Panel from '$lib/components/common/Panel.svelte';

	interface Props {
		children: Snippet;
	}

	let { children }: Props = $props();
</script>

<div class="strip">
	<Panel tone="recessed" inset="md" corner="md">
		<div class="bar">
			{@render children()}
		</div>
	</Panel>
</div>

<style>
	.strip {
		margin-block-end: var(--space-4);
	}

	.bar {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2) var(--space-4);
		min-inline-size: 0;
	}

	/* The queue's sentence keeps the reading measure; the room left goes after it, so the presses
	   end at the bar's far edge. */
	.bar > :global(p) {
		max-inline-size: var(--reading-measure);
		margin-inline-end: auto;
	}
</style>
