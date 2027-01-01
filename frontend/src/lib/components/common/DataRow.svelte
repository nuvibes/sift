<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'DataRow',
		category: 'composition',
		role: 'one row of a list, whose cells obey the columns the list declared',
		basis: 'site:<li>',
		states: ['default', 'selected', 'in declared columns', 'folded', 'opened out']
	} satisfies DesignEntry;

	export const INSIDE_CONTROL = 'button, a, input, select, textarea, label, [role="menu"]';

	export const TYPING_FIELD =
		'input:not([type="checkbox"]):not([type="radio"]):not([type="button"]):not([type="submit"]), textarea, select, [contenteditable]:not([contenteditable="false"])';
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: bits-ui has no list or table primitive. */
	import { getContext, type Snippet } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { COLUMNS, type Declared } from '$lib/components/common/DataRows.svelte';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import RowMenu from '$lib/components/common/RowMenu.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import type { Verb } from '$lib/components/common/verbs';

	interface Props {
		compact?: boolean;
		selected?: boolean;
		children?: Snippet;
		cells?: Record<string, Snippet>;
		spans?: Record<string, string>;
		indent?: number;
		expanded?: boolean;
		ontoggle?: () => void;
		toggleLabel?: string;
		trailing?: Snippet;
		figure?: string;
		actions?: Snippet;
		expansion?: Snippet;
		verbs?: readonly Verb[];
		ids?: string[];
		menuLabel?: string;
		menuHeading?: string;
		label?: string;
		onpress?: (event: MouseEvent | KeyboardEvent) => void;
		onkeys?: (event: KeyboardEvent) => void;
	}

	let {
		compact = false,
		selected = false,
		children,
		cells,
		spans,
		indent = 0,
		expanded = false,
		ontoggle,
		toggleLabel = 'this row',
		trailing,
		figure,
		actions,
		expansion,
		verbs,
		ids = [],
		menuLabel = 'Actions',
		menuHeading,
		label,
		onpress,
		onkeys
	}: Props = $props();

	const offered = $derived(verbs !== undefined && verbs.length > 0);

	const declared = getContext<Declared | undefined>(COLUMNS);
	// svelte-ignore state_referenced_locally
	if (cells && !declared) {
		throw new Error('DataRow: cells were given in a list that declared no columns');
	}

	const across = $derived(declared !== undefined && cells === undefined);

	const placed = $derived.by(() => {
		if (!declared || !cells) return [];
		const ids = declared.columns.map((column) => column.id);
		const out: { id: string; end: boolean; run: number; first: boolean }[] = [];
		for (let at = 0; at < declared.columns.length;) {
			const column = declared.columns[at];
			const last = spans?.[column.id];
			const through = last === undefined ? at : ids.indexOf(last);
			const run = through > at ? through - at + 1 : 1;
			out.push({ id: column.id, end: column.align === 'end', run, first: at === 0 });
			at += run;
		}
		return out;
	});

	// svelte-ignore state_referenced_locally
	if (declared && cells && declared.actions === undefined && (actions || offered)) {
		throw new Error('DataRow: this row has actions but its list declared no actions track');
	}
	// svelte-ignore state_referenced_locally
	if (declared && cells && ontoggle && !declared.folds) {
		throw new Error('DataRow: this row folds but its list declared no track for the arrow');
	}

	let menuOpen = $state(false);

	function inside(event: Event): boolean {
		return (event.target as Element | null)?.closest(INSIDE_CONTROL) !== null;
	}

	function pressed(event: MouseEvent) {
		if (!onpress || inside(event)) return;
		onpress(event);
	}

	function typed(event: KeyboardEvent) {
		if (onkeys && !(event.target as Element | null)?.closest(TYPING_FIELD)) {
			onkeys(event);
			if (event.defaultPrevented) return;
		}
		if (!onpress || inside(event)) return;
		if (event.key !== 'Enter' && event.key !== ' ') return;
		event.preventDefault();
		onpress(event);
	}
</script>

{#snippet line()}
	<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
	<!-- svelte-ignore a11y_no_noninteractive_tabindex -->
	<div
		class="row"
		role={onpress || onkeys ? 'group' : undefined}
		aria-label={onpress || onkeys ? label : undefined}
		class:columned={declared !== undefined}
		class:across
		class:compact
		class:selected
		class:pressable={onpress !== undefined}
		class:keyed={onkeys !== undefined}
		tabindex={onpress || onkeys ? 0 : undefined}
		onclick={pressed}
		onkeydown={typed}
	>
		{#if across}
			<div class="cell across">{@render children?.()}</div>
		{:else if declared}
			{#each placed as cell (cell.id)}
				<div
					class="cell"
					class:end={cell.end}
					style:grid-column-end={cell.run > 1 ? `span ${cell.run}` : undefined}
					style:--row-indent={cell.first && indent > 0 ? indent : undefined}
					class:indented={cell.first && indent > 0}
				>
					{@render cells?.[cell.id]?.()}
				</div>
			{/each}
			{#if declared.actions !== undefined || declared.folds}
				<div class="cell do" class:folds={declared.folds} class:standing={declared.standing}>
					{#if actions || offered}
						<div class="actions">
							{@render actions?.()}
							{#if offered}
								<RowMenu
									verbs={verbs ?? []}
									{ids}
									label={menuLabel}
									heading={menuHeading}
									bind:open={menuOpen}
								/>
							{/if}
						</div>
					{/if}
					{@render arrow()}
				</div>
			{/if}
		{:else}
			<div
				class="subject"
				class:indented={indent > 0}
				style:--row-indent={indent > 0 ? indent : undefined}
			>
				{@render children?.()}
			</div>

			{#if trailing || figure !== undefined}
				<div class="trailing data">
					{@render trailing?.()}
					{#if figure !== undefined}<span class="figure">{figure}</span>{/if}
				</div>
			{/if}

			{#if actions || offered}
				<div class="actions">
					{@render actions?.()}
					{#if offered}
						<RowMenu
							verbs={verbs ?? []}
							{ids}
							label={menuLabel}
							heading={menuHeading}
							bind:open={menuOpen}
						/>
					{/if}
				</div>
			{/if}

			{@render arrow()}
		{/if}
	</div>
{/snippet}

{#snippet arrow()}
	{#if ontoggle}
		<span class="disclose">
			<Tooltip label={expanded ? 'Show less' : 'Show more'}>
				<Button
					tone="ghost"
					icon={expanded ? 'expand_less' : 'expand_more'}
					aria-label="{expanded ? 'Show less' : 'Show more'}: {toggleLabel}"
					aria-expanded={expanded}
					onclick={() => ontoggle?.()}
				/>
			</Tooltip>
		</span>
	{/if}
{/snippet}

<li class="line" class:columned={declared !== undefined}>
	{#if offered}
		<ContextMenu label={menuLabel} triggerClass="row-trigger">
			{@render line()}
			{#snippet items()}
				<VerbMenuItems verbs={verbs ?? []} {ids} heading={menuHeading} />
			{/snippet}
		</ContextMenu>
	{:else}
		{@render line()}
	{/if}

	{#if declared !== undefined && expansion}
		<div class="expansion">{@render expansion()}</div>
	{:else}
		{@render expansion?.()}
	{/if}
</li>

<style>
	:global(.row-trigger) {
		display: contents;
	}

	.row.pressable {
		cursor: pointer;
	}

	.row.pressable:focus-visible,
	.row.keyed:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	.row {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		min-block-size: var(--touch-target);
		flex-wrap: wrap;
		padding-block: var(--space-1);
		padding-inline: var(--space-3);
		border-radius: var(--radius-sm);
		--row-ground: transparent;
		transition: background-color var(--dur-instant) var(--ease);
	}

	.row.selected {
		--row-ground: var(--selected-row);
		--row-solid: var(--selected-row);
		background-color: var(--row-ground);
		color: var(--selected-row-ink);
	}

	:global(.line) + .line {
		border-block-start: 1px solid var(--sift-line);
	}

	:global(.line:has(> .row.across, > .row-trigger > .row.across)) + .line {
		border-block-start: 0;
	}

	:global(.line) + .line:has(> .row.across, > .row-trigger > .row.across) {
		border-block-start: 0;
	}

	.row.compact {
		min-block-size: var(--control-height);
	}

	.row:hover {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), var(--row-ground));
	}

	.row.pressable:active {
		background-color: color-mix(in srgb, currentColor var(--layer-pressed), var(--row-ground));
	}

	.line.columned,
	.row.columned,
	.expansion {
		display: grid;
		grid-column: 1 / -1;
		grid-template-columns: subgrid;
		align-items: center;
	}

	.expansion {
		padding-inline: var(--space-3);
	}

	.expansion > :global(*) {
		grid-column: 1 / -1;
	}

	.row.columned {
		column-gap: normal;
	}

	.row.across {
		min-block-size: 0;
		padding-block: var(--space-2) 0;
	}

	.row.across:hover {
		background: none;
	}

	.cell {
		min-inline-size: 0;
	}

	.cell.across {
		grid-column: 1 / -1;
	}

	.cell.end {
		justify-self: end;
		text-align: end;
		font-variant-numeric: tabular-nums;
	}

	.row.columned {
		position: relative;
	}

	.cell.do {
		display: contents;
	}

	.cell.do.folds {
		display: flex;
		position: relative;
		align-self: stretch;
		align-items: center;
		justify-content: flex-end;
	}

	.cell.do .actions {
		position: absolute;
		inset-block: 0;
		inset-inline-end: 0;
		inline-size: max-content;
		flex-wrap: nowrap;
		padding-inline: var(--space-2) var(--space-3);
		border-radius: var(--radius-sm);
		--actions-ground: color-mix(
			in srgb,
			currentColor var(--layer-hover),
			var(--row-solid, var(--data-row-base, var(--sift-bg)))
		);
		background-color: var(--actions-ground);
		pointer-events: none;
	}

	.cell.do .actions::before {
		content: '';
		position: absolute;
		inset-block: 0;
		inset-inline-end: 100%;
		inline-size: var(--space-12);
		background: linear-gradient(to left, var(--actions-ground), transparent);
		pointer-events: none;
	}

	.cell.do .actions:not(:has(*)) {
		display: none;
	}

	.cell.do.folds .actions {
		inset-inline-end: calc(100% + var(--space-1));
		padding-inline-end: 0;
	}

	.row:hover .cell.do .actions,
	.row:focus-within .cell.do .actions {
		pointer-events: auto;
	}

	.cell.do.standing {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		gap: var(--space-1);
	}

	.cell.do.standing .actions {
		position: static;
		padding-inline: 0;
		background: none;
	}

	.cell.do.standing .actions::before {
		display: none;
	}

	@media (hover: none) {
		.cell.do {
			display: flex;
			align-items: center;
			justify-content: flex-end;
			gap: var(--space-1);
		}

		.cell.do .actions,
		.cell.do.folds .actions {
			position: static;
			padding-inline: 0;
			background: none;
			pointer-events: auto;
		}

		.cell.do .actions::before {
			display: none;
		}
	}

	.indented {
		padding-inline-start: calc(var(--row-indent) * var(--space-5));
	}

	.disclose {
		display: inline-flex;
		flex: none;
		order: 3;
		color: var(--sift-ink-3);
	}

	.subject {
		flex: 1 1 var(--row-subject-floor, 16rem);
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.subject {
			flex-basis: var(--row-subject-floor, 8rem);
		}

		.row.columned:has(:global(.btn.link)) {
			padding-block-end: var(--space-3);
		}
	}

	.trailing {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		flex: none;
		order: 2;
		margin-inline-start: auto;
		color: var(--sift-ink-2);
		font-variant-numeric: tabular-nums;
	}

	.figure {
		min-inline-size: var(--data-figure);
		text-align: end;
	}

	.actions {
		display: flex;
		align-items: center;
		flex-wrap: wrap;
		gap: var(--space-1);
		flex: none;
		order: 1;
		margin-inline-start: auto;
		opacity: 0;
		transition: opacity var(--dur-instant) var(--ease);
	}

	.row:hover .actions,
	.row:focus-within .actions {
		opacity: 1;
	}

	@media (hover: hover) {
		.row:has(.cell:not(.do) :global(:is(form, input, textarea):focus-within)) .actions {
			opacity: 0;
			pointer-events: none;
		}
	}

	@media (hover: none) {
		.actions {
			opacity: 1;
		}
	}
</style>
