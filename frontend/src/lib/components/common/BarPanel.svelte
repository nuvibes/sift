<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'BarPanel',
		category: 'surface',
		role: 'a panel hung from the screen bar: ground, edge, corner and inset in one place',
		basis: 'composes:Panel',
		states: ['default']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: this is a box on a surface: ground, edge, corner, inset. */

	import type { Snippet } from 'svelte';
	import Panel from '$lib/components/common/Panel.svelte';

	interface Props {
		children: Snippet;
		label?: string;
		row?: boolean;
	}

	let { children, label, row = false }: Props = $props();
</script>

<div class="bar-panel">
	<Panel inset="md" corner="lg" floating {label} {row}>
		{@render children()}
	</Panel>
</div>

<style>
	.bar-panel {
		margin-inline: var(--bar-panel-inset, var(--space-4));
		margin-block-end: var(--space-2);
	}

	:global(.screen-box:fullscreen) .bar-panel :global(.panel) {
		background: var(--sift-scrim);
		backdrop-filter: blur(var(--blur-glass));
		box-shadow: var(--elev-3);
	}

	:global(.screen-box:fullscreen) .bar-panel :global(.panel) {
		--sift-surface-3: var(--sift-scrim);
	}
</style>
