<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ShellBanner',
		category: 'surface',
		role: 'the quiet line across the top of the app with something to press at the end',
		basis: 'own',
		states: ['info', 'warn', 'with an act']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: a line of text with something to press at the end of it. */

	import type { Snippet } from 'svelte';

	interface Props {
		children: Snippet;
		action?: Snippet;
		testId?: string;
		wraps?: boolean;
	}

	let { children, action, testId, wraps = false }: Props = $props();
</script>

<div class="banner" class:wraps role="status" data-testid={testId}>
	<p>{@render children()}</p>
	{#if action}{@render action()}{/if}
</div>

<style>
	.banner {
		display: flex;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-3);
		padding: var(--space-2) var(--space-4);
		background: var(--sift-surface-2);
		border-bottom: 1px solid var(--sift-line);
	}

	p {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.wraps {
		flex-wrap: wrap;
	}

	.wraps p {
		flex: 1 1 auto;
	}

	.banner :global(a) {
		color: var(--sift-ink);
	}
</style>
