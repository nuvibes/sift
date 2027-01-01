<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Panel',
		category: 'surface',
		role: 'a box standing on a surface: ground, edge, corner and inset, decided once',
		basis: 'own',
		states: ['raised', 'recessed', 'caution', 'elevated', 'edgeless', 'row']
	} satisfies DesignEntry;

	export type PanelTone = 'raised' | 'recessed' | 'caution';
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: a box on a surface has no behaviour (ground, edge, corner, inset) and the library ships behaviour. */

	import type { Snippet } from 'svelte';

	interface Props {
		children: Snippet;
		tone?: PanelTone;
		inset?: 'xs' | 'sm' | 'md' | 'lg';
		corner?: 'md' | 'lg';
		elevated?: boolean | 'low';
		floating?: boolean;
		edge?: boolean;
		gap?: 'sm' | 'md';
		row?: boolean;
		label?: string;
	}

	let {
		children,
		tone = 'raised',
		inset = 'md',
		corner = 'lg',
		elevated = false,
		floating = false,
		edge = true,
		gap = 'md',
		row = false,
		label
	}: Props = $props();
</script>

<div
	class="panel {tone} inset-{inset} corner-{corner} gap-{gap}"
	class:elevated={Boolean(elevated)}
	class:low={elevated === 'low'}
	class:floating={floating || Boolean(elevated)}
	class:edgeless={!edge}
	class:row
	role={label ? 'group' : undefined}
	aria-label={label}
>
	{@render children()}
</div>

<style>
	.panel {
		display: grid;
		gap: var(--space-3);
		min-inline-size: 0;
		border: 1px solid var(--sift-line);
	}

	.raised {
		background: var(--sift-surface-2);
	}

	.raised:not(.floating) {
		border-color: transparent;
		background: var(--sift-card);
	}

	.raised.edgeless:not(.floating) {
		background: var(--sift-card-fill);
	}

	.recessed {
		background: var(--sift-surface-1);
	}

	.caution {
		background: var(--sift-warn-bg);
		border-color: var(--sift-warn);
	}

	.inset-xs {
		padding: var(--space-1);
	}

	.inset-sm {
		padding: var(--space-2);
	}

	.inset-md {
		padding: var(--space-3);
	}

	.inset-lg {
		padding: var(--space-4);
	}

	.corner-md {
		border-radius: var(--radius-md);
	}

	.corner-lg {
		border-radius: var(--radius-lg);
	}

	.elevated {
		box-shadow: var(--elev-3);
	}

	.elevated.low {
		box-shadow: var(--elev-2);
	}

	.edgeless {
		border-color: transparent;
	}

	.gap-sm {
		gap: var(--space-2);
	}

	.row {
		display: flex;
		flex-wrap: wrap;
		align-items: flex-start;
		gap: var(--space-2);
	}
</style>
