<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Tree',
		category: 'composition',
		role: 'a folder tree that expands, collapses and holds a pick',
		basis: 'own',
		states: ['shut', 'open', 'picked']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: bits-ui has no tree. */
	import SharingMark from '$lib/components/common/SharingMark.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { SvelteSet } from 'svelte/reactivity';
	import type { Snippet } from 'svelte';
	import ContextMenu from './ContextMenu.svelte';
	import MenuButton from './MenuButton.svelte';
	import { INSIDE_CONTROL } from './DataRow.svelte';
	import { flattenTree, type TreeNode } from './tree';
	import type { Selection } from './selection.svelte';
	import type { TileGesture } from './tile-gesture.svelte';

	interface Props {
		nodes: readonly TreeNode[];
		selectedId?: string;
		label: string;
		onselect?: (id: string) => void;
		rowMenu?: Snippet<[string, string]>;
		onsharing?: (id: string, label: string) => void;
		selection?: Selection;
		gesture?: TileGesture;
	}

	let {
		selectedId = $bindable(),
		nodes,
		label,
		onselect,
		rowMenu,
		onsharing,
		selection,
		gesture
	}: Props = $props();

	function menuName(id: string, name: string): string {
		const many = selection && selection.has(id) && selection.count > 1;
		return many ? `Actions for ${counted(selection.count)} folders` : `Actions for ${name}`;
	}

	let expanded = $state(new SvelteSet<string>());

	const rows = $derived(flattenTree(nodes, expanded));

	let focusedId = $state<string | null>(null);
	const focused = $derived(
		rows.some((row) => row.node.id === focusedId) ? focusedId : (rows[0]?.node.id ?? null)
	);

	function toggle(id: string) {
		if (expanded.has(id)) expanded.delete(id);
		else expanded.add(id);
	}

	let menuFor = $state<string | null>(null);

	function select(id: string) {
		selectedId = id;
		focusedId = id;
		if (rows.find((row) => row.node.id === id)?.hasChildren) toggle(id);
		onselect?.(id);
	}

	function clicked(id: string, event: MouseEvent | KeyboardEvent) {
		if (!selection) {
			select(id);
			return;
		}
		if (gesture) {
			focusedId = id;
			if (!gesture.handled(id, event)) select(id);
			return;
		}
		const picking = selection.count > 0 || event.ctrlKey || event.metaKey || event.shiftKey;
		if (!picking) {
			select(id);
			return;
		}
		event.preventDefault();
		event.stopPropagation();
		focusedId = id;
		selection.pick(
			id,
			event,
			rows.map((row) => row.node.id)
		);
	}

	function move(to: number) {
		const next = rows[to];
		if (!next) return;
		focusedId = next.node.id;
		document.getElementById(`tree-${next.node.id}`)?.focus();
	}

	function onkeydown(event: KeyboardEvent) {
		const index = rows.findIndex((row) => row.node.id === focused);
		if (index === -1) return;
		const row = rows[index];

		switch (event.key) {
			case 'ArrowDown':
				move(index + 1);
				break;
			case 'ArrowUp':
				move(index - 1);
				break;
			case 'ArrowRight':
				if (row.hasChildren && !row.expanded) toggle(row.node.id);
				else if (row.expanded) move(index + 1);
				break;
			case 'ArrowLeft':
				if (row.expanded) toggle(row.node.id);
				else {
					const parent = rows.findLastIndex((r, i) => i < index && r.level < row.level);
					if (parent !== -1) move(parent);
				}
				break;
			case 'Enter':
			case ' ':
				clicked(row.node.id, event);
				break;
			default:
				return;
		}
		event.preventDefault();
	}
</script>

<ul
	class="tree"
	role="tree"
	aria-label={label}
	aria-multiselectable={selection ? true : undefined}
	{onkeydown}
>
	{#each rows as row (row.node.id)}
		{@const id = row.node.id}
		<!-- svelte-ignore a11y_click_events_have_key_events -->
		<li
			id="tree-{id}"
			role="treeitem"
			class="row"
			class:selected={selectedId === id}
			class:picked={selection?.has(id) ?? false}
			aria-level={row.level + 1}
			aria-selected={selection ? selection.has(id) : selectedId === id}
			data-tile-id={gesture ? id : undefined}
			onpointerdown={gesture ? (event) => gesture.pressStart(id, event) : undefined}
			onpointerup={gesture ? () => gesture.pressEnd() : undefined}
			onpointerleave={gesture ? () => gesture.pressEnd() : undefined}
			onpointercancel={gesture ? () => gesture.pressEnd() : undefined}
			aria-expanded={row.hasChildren ? row.expanded : undefined}
			tabindex={focused === id ? 0 : -1}
			onclick={(event) => {
				if ((event.target as Element | null)?.closest(INSIDE_CONTROL)) return;
				clicked(id, event);
			}}
			onfocus={() => (focusedId = id)}
		>
			{#each Array.from({ length: row.level }) as _, level (level)}
				<span class="guide"></span>
			{/each}

			{#if row.hasChildren}
				<button
					class="chevron"
					class:open={row.expanded}
					tabindex="-1"
					aria-label={row.expanded ? 'Collapse' : 'Expand'}
					onclick={(event) => {
						event.stopPropagation();
						toggle(id);
					}}
				>
					<Icon name="chevron_right" size={16} />
				</button>
			{:else}
				<span class="chevron"></span>
			{/if}

			<Icon name="folder" size={16} filled={selectedId === id} />
			<span class="label">{row.node.label}</span>
			{#if rowMenu}
				<ContextMenu triggerClass="row-menu" label={menuName(id, row.node.label)}>
					<!-- svelte-ignore a11y_click_events_have_key_events -->
					<!-- svelte-ignore a11y_no_static_element_interactions -->
					<span class="menu-zone" onclick={(event) => clicked(id, event)}></span>
					{#snippet items()}{@render rowMenu(id, row.node.label)}{/snippet}
				</ContextMenu>
				<span class="dots">
					<MenuButton
						label={menuName(id, row.node.label)}
						open={menuFor === id}
						onOpenChange={(next) => (menuFor = next ? id : null)}
					>
						{@render rowMenu(id, row.node.label)}
					</MenuButton>
				</span>
			{/if}

			{#if row.node.shared || row.node.restricted || row.node.hidden || row.node.refused}
				<span class="mark-slot">
					<SharingMark
						what="folder"
						shared={row.node.shared}
						restricted={row.node.restricted}
						shared_here={row.node.shared_here}
						restricted_here={row.node.restricted_here}
						guests_off={row.node.guests_off}
						hidden={row.node.hidden}
						refused={row.node.refused}
						onopen={onsharing ? () => onsharing?.(id, row.node.label) : undefined}
					/>
				</span>
			{/if}

			{#if row.node.count !== undefined}
				<span class="count data">{counted(row.node.count)}</span>
			{/if}
		</li>
	{/each}
</ul>

<style>
	.tree {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	:global(.row-menu) {
		display: contents;
	}

	.menu-zone {
		position: absolute;
		inset: 0;
		border-radius: inherit;
	}

	.dots {
		position: relative;
		margin-inline-start: auto;
		display: inline-flex;
	}

	.chevron,
	.mark-slot {
		position: relative;
		z-index: 1;
	}

	.mark-slot {
		display: inline-flex;
		align-items: center;
	}

	.row {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		block-size: var(--space-8);
		padding-inline: var(--space-2);
		border-radius: var(--radius-sm);
		color: var(--sift-ink-2);
		cursor: pointer;
		position: relative;
		transition: background-color var(--dur-instant) var(--ease);
	}

	.row:hover {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
	}

	.row.selected {
		background: var(--sift-accent-bg);
		color: var(--sift-ink);
	}

	.row.picked {
		box-shadow: var(--focus-ring);
	}

	.row.selected::before {
		content: '';
		position: absolute;
		left: 0;
		top: 50%;
		translate: 0 -50%;
		inline-size: var(--marker-bar-width);
		block-size: var(--space-4);
		border-radius: 0 var(--radius-sm) var(--radius-sm) 0;
		background: var(--sift-accent);
	}

	.row:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.guide {
		inline-size: var(--space-4);
		block-size: 100%;
		flex: none;
		border-inline-start: 1px solid var(--sift-line);
	}

	.chevron {
		display: flex;
		align-items: center;
		justify-content: center;
		inline-size: var(--icon-16);
		block-size: var(--icon-16);
		flex: none;
		border: 0;
		padding: 0;
		background: none;
		color: inherit;
		cursor: pointer;
		transition: rotate var(--dur-fast) var(--ease);
	}

	.chevron.open {
		rotate: 90deg;
	}

	.label {
		flex: 1;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.count {
		flex: none;
		color: var(--sift-ink-3);
		font-variant-numeric: tabular-nums;
	}
</style>
