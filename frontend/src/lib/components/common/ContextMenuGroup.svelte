<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ContextMenuGroup',
		category: 'surface',
		role: 'a run of menu rows that belong together, fenced from the run before it by a line',
		basis: 'bits-ui:ContextMenu',
		states: ['the first group', 'a later group', 'with its heading']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import { ContextMenu } from 'bits-ui';
	import ContextMenuSeparator from './ContextMenuSeparator.svelte';

	interface Props {
		children: Snippet;
		label?: string;
		heading?: boolean;
	}

	let { children, label, heading = false }: Props = $props();
	const drawn = $derived(heading && Boolean(label));
</script>

<ContextMenu.Group class="menu-group" aria-label={drawn ? undefined : label}>
	<ContextMenuSeparator />
	{#if drawn}
		<ContextMenu.GroupHeading class="menu-heading">{label}</ContextMenu.GroupHeading>
	{/if}
	{@render children()}
</ContextMenu.Group>

<style>
	:global(.menu-group:first-child > .menu-separator),
	:global(.menu-group > .menu-separator:only-child) {
		display: none;
	}

	:global(.menu-group:has(> .menu-heading):not(:has([role^='menuitem']))) {
		display: none;
	}

	:global(.menu-heading) {
		padding: var(--space-2) var(--space-2) var(--space-1);
		font: var(--text-label);
		color: var(--sift-ink-3);
		cursor: default;
		user-select: none;
	}
</style>
