<script lang="ts">
	/* WHY NOT BITS-UI: there is no toolbar surface in it. */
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

	.bar > :global(p) {
		max-inline-size: var(--reading-measure);
		margin-inline-end: auto;
	}
</style>
