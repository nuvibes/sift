<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'DataRows',
		category: 'composition',
		role: 'a list of rows with its columns declared once, so every row lines up',
		basis: 'own',
		states: ['default', 'empty', 'columns declared']
	} satisfies DesignEntry;

	export interface Column {
		id: string;
		label?: string;
		width: string;
		align?: 'start' | 'end';
	}

	export interface Declared {
		columns: readonly Column[];
		actions: string | undefined;
		folds?: boolean;
		standing?: boolean;
	}

	export const FOLD_TRACK = 'var(--control-height)';

	export const COLUMNS = Symbol('data-rows-columns');

	const CONTENT_SIZED = /\b(auto|max-content|min-content|fit-content)\b/;

	export function checkColumns(columns: readonly Column[], actions: string | undefined): void {
		const ids = new Set<string>();
		for (const column of columns) {
			if (ids.has(column.id))
				throw new Error(`DataRows: the column "${column.id}" is declared twice`);
			ids.add(column.id);
			if (CONTENT_SIZED.test(column.width)) {
				throw new Error(
					`DataRows: the column "${column.id}" is sized by its content (${column.width}); give it a length or a share`
				);
			}
		}
		if (actions !== undefined && CONTENT_SIZED.test(actions)) {
			throw new Error(`DataRows: the actions track is sized by its content (${actions})`);
		}
	}

	export function tracksOf(declared: Declared): string {
		if (declared.standing) return touchTracksOf(declared);
		const widths = declared.columns.map((column) => column.width);
		if (declared.folds) widths.push(FOLD_TRACK);
		return widths.join(' ');
	}

	export function touchTracksOf(declared: Declared): string {
		const widths = declared.columns.map((column) => column.width);
		const tail = declared.actions ?? (declared.folds ? FOLD_TRACK : undefined);
		if (tail !== undefined) widths.push(tail);
		return widths.join(' ');
	}
</script>

<script lang="ts" generics="T">
	/* WHY NOT BITS-UI: bits-ui has no list primitive, and the thing worth having here is not a widget at all: it is the rule that holds a live list still while a pointer or the keyboard is inside it. */
	import { getContext, setContext, type Snippet } from 'svelte';
	import { applyFrozenOrder } from './frozen-order';

	interface Props {
		items: readonly T[];
		key: (item: T) => string;
		row: Snippet<[T]>;
		label: string;
		columns?: readonly Column[];
		actions?: string;
		folds?: boolean;
		standing?: boolean;
		edges?: boolean;
		ruledHeads?: boolean;
	}

	let {
		items,
		key,
		row,
		label,
		columns,
		actions,
		folds = false,
		standing = false,
		edges = false,
		ruledHeads = false
	}: Props = $props();

	const inherited = getContext<Declared | undefined>(COLUMNS);
	// svelte-ignore state_referenced_locally
	const own: Declared | undefined = columns ? { columns, actions, folds, standing } : undefined;
	if (own) checkColumns(own.columns, own.actions);
	const declared = own ?? inherited;
	const nested = own === undefined && inherited !== undefined;
	setContext(COLUMNS, declared);

	const headed = own !== undefined && own.columns.some((column) => column.label);

	let frozenKeys = $state<string[] | null>(null);

	const shown = $derived(applyFrozenOrder(items, frozenKeys, key));

	function hold() {
		if (frozenKeys === null) frozenKeys = shown.map(key);
	}

	function releaseForPress(event: MouseEvent) {
		if (frozenKeys === null) return;
		frozenKeys = null;
		const list = event.currentTarget as HTMLElement;
		requestAnimationFrame(() => {
			if (list.matches(':hover') || list.contains(document.activeElement)) hold();
		});
	}

	function releaseOnBlur(event: FocusEvent) {
		const next = event.relatedTarget;
		const list = event.currentTarget as HTMLElement;
		if (next instanceof Node && list.contains(next)) return;
		frozenKeys = null;
	}
</script>

<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
<ul
	class="rows"
	class:columned={declared !== undefined}
	class:nested
	class:edges
	style:--data-tracks={own ? tracksOf(own) : undefined}
	style:--data-tracks-touch={own ? touchTracksOf(own) : undefined}
	aria-label={label}
	onpointerenter={hold}
	onpointerleave={() => (frozenKeys = null)}
	onfocusin={hold}
	onfocusout={releaseOnBlur}
	onclickcapture={releaseForPress}
>
	{#if headed && own}
		<li class="heads" class:ruled={ruledHeads}>
			{#each own.columns as column (column.id)}
				<span class="head" class:end={column.align === 'end'}>{column.label ?? ''}</span>
			{/each}
			{#if own.actions !== undefined || own.folds}<span
					class="head tail"
					class:rest={own.folds || own.standing}
				></span>{/if}
		</li>
	{/if}
	{#each shown as item (key(item))}
		{@render row(item)}
	{/each}
</ul>

<style>
	.rows {
		list-style: none;
		margin: 0;
		padding: 0;
	}

	.rows.columned {
		display: grid;
		grid-template-columns: var(--data-tracks);
		column-gap: var(--space-4);
	}

	.head.tail:not(.rest) {
		display: none;
	}

	@media (hover: none) {
		.rows.columned {
			grid-template-columns: var(--data-tracks-touch);
		}

		.head.tail {
			display: block;
		}
	}

	.rows.nested {
		grid-column: 1 / -1;
		grid-template-columns: subgrid;
	}

	.heads {
		display: grid;
		grid-column: 1 / -1;
		grid-template-columns: subgrid;
		padding-inline: var(--space-3);
		padding-block-end: var(--space-1);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.head.end {
		text-align: end;
	}

	.rows.edges {
		margin-inline-start: calc(-1 * var(--space-2));
		margin-inline-end: calc(-1 * var(--space-3));
	}

	.rows.edges > :global(.line > .row),
	.rows.edges > :global(.line > .row-trigger > .row),
	.rows.edges > .heads {
		padding-inline-start: var(--space-2);
	}

	.rows.edges > .heads.ruled {
		align-items: center;
		min-block-size: var(--touch-target);
		padding-block: var(--space-1);
	}

	.rows.edges > .heads.ruled + :global(.line) {
		border-block-start: 1px solid transparent;
	}

	.rows.edges > .heads.ruled + :global(.line),
	.rows.edges > :global(.line + .line) {
		border-block-start-color: transparent;
		background-image: linear-gradient(var(--sift-line), var(--sift-line));
		background-repeat: no-repeat;
		background-origin: border-box;
		background-position: var(--space-2) 0;
		background-size: calc(100% - var(--space-2) - var(--space-3)) 1px;
	}

	.rows.edges > :global(.line:has(> .row.across, > .row-trigger > .row.across) + .line),
	.rows.edges > :global(.line + .line:has(> .row.across, > .row-trigger > .row.across)) {
		background-image: none;
	}
</style>
