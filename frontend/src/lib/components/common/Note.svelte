<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Note',
		category: 'composition',
		role: 'a standing fact about a screen, said with a symbol in front of it',
		basis: 'own',
		states: ['info', 'caution']
	} satisfies DesignEntry;

	export type NoteTone = 'info' | 'caution';
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: bits-ui ships behaviour, and an aside has none: no focus, no keyboard, no state. */

	import type { Snippet } from 'svelte';

	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';

	interface Props {
		tone?: NoteTone;
		icon?: IconName;
		children: Snippet;
	}

	let { tone = 'info', icon, children }: Props = $props();

	const glyph = $derived(icon ?? (tone === 'caution' ? 'warning' : 'info'));
</script>

<p class="note {tone}">
	<Icon name={glyph} size={16} />
	<span>{@render children()}</span>
</p>

<style>
	.note {
		display: flex;
		flex-direction: row;
		align-items: flex-start;
		gap: var(--space-2);
		margin: 0;
		font: var(--text-body-sm);
		max-inline-size: 60ch;
	}

	.note :global(.icon) {
		flex-shrink: 0;
		margin-block-start: 0.125rem;
		margin-block-start: calc((1lh - 16px) / 2);
	}

	.info {
		color: var(--sift-ink-3);
	}

	.caution {
		color: var(--sift-ink-2);
	}

	.caution :global(.icon) {
		color: var(--sift-warn);
	}
</style>
