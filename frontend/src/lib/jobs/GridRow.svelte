<script lang="ts">
	/* One row of the tasks' table: a task, a part of one, or a run of the queue, in the one shape
	 * whatever its state. What the row has more to say of opens under it. */
	import type { Snippet } from 'svelte';
	import { Badge, Button, ProgressBar, Tooltip } from '$lib/components/common';
	import { givePressSize } from '$lib/components/common/press-size';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import HintPress from '$lib/tips/HintPress.svelte';
	import { COPY } from './JobsScreen.search';
	import type { Chip } from './standing';
	import type { Count } from './task-table';

	interface Props {
		/** The address a search or a link lands on. */
		id?: string;
		/** What the row is about, for its presses' names. */
		title: string;
		/** The name as drawn, where it is more than its words. */
		name?: Snippet;
		/** One sentence on what it does, behind the mark at the end of its name. */
		help?: string;
		chip: Chip | null;
		/** What stands beside the state, where the state alone leaves something out. */
		beside?: string;
		count?: Count | null;
		left?: Snippet | string;
		last?: Snippet;
		/** Whether `last` has anything to say. */
		ran?: boolean;
		when?: string;
		/** A part of the row above it. */
		part?: boolean;
		compact?: boolean;
		opened?: boolean;
		/** Opens and folds the row; absent, it has nothing under it. */
		ontoggle?: () => void;
		/** The presses that stand on the row, and the menu behind its dots. */
		presses?: Snippet;
		/** The one of them a stopped row waits for, which stands on it on a phone too. */
		needed?: Snippet;
		dots?: Snippet;
		/** What stands under an opened row: its sentences, then rows of its own. */
		detail?: Snippet;
		rows?: Snippet;
	}

	let {
		id,
		title,
		name,
		help = '',
		chip,
		beside = '',
		count = null,
		left = '',
		last,
		ran = false,
		when = '',
		part = false,
		compact = false,
		opened = false,
		ontoggle,
		presses,
		needed,
		dots,
		detail,
		rows
	}: Props = $props();

	const turn = $derived(opened ? COPY.list.showLess : COPY.list.showMore);

	/* A row of a dense table: its presses are the small ones; on a phone they are a finger's. */
	givePressSize(() => (phoneWidth.yes ? undefined : 'small'));
</script>

<div
	class="task-row"
	class:part
	class:compact
	class:counted={count !== null}
	role="row"
	{id}
	data-task-row={title}
>
	<div class="name" role="rowheader">
		<span class="caret">
			{#if ontoggle}
				<Tooltip label={turn}>
					<Button
						tone="ghost"
						icon={opened ? 'expand_more' : 'chevron_right'}
						aria-expanded={opened}
						aria-label="{turn}: {COPY.details(title)}"
						onclick={ontoggle}
					/>
				</Tooltip>
			{/if}
		</span>
		<span class="words">
			{#if name}{@render name()}{:else}{title}{/if}{#if help}<span class="about">
					<HintPress heading={title} sentence={help} label={COPY.about(title)} />
				</span>{/if}
		</span>
	</div>
	<div class="state" role="cell" data-live>
		{#if chip}<Badge state={chip.state} label={chip.word} wraps />{/if}
		{#if beside}<span>{beside}</span>{/if}
	</div>
	<div class="done" role="cell" data-live>
		{#if count}
			{#if count.share !== undefined}
				<span class="bar"><ProgressBar value={count.share} label="{title}: {count.said}" /></span>
			{/if}
			<span class="figure">{count.said}</span>
		{/if}
	</div>
	<div class="left" role="cell" data-live>
		{#if typeof left === 'string'}{left}{:else}{@render left()}{/if}
	</div>
	<div class="last wide" role="cell" data-live>
		{#if ran}{@render last?.()}{/if}
	</div>
	<div class="when wide" role="cell">{when}</div>
	<div class="acts" role="cell">
		<!-- On a phone the presses are behind the dots at the name's end, but the one it waits for. -->
		{#if phoneWidth.yes}
			{#if needed}<span class="needed">{@render needed()}</span>{/if}
		{:else}
			<span class="presses">{@render presses?.()}</span>
		{/if}
		{@render dots?.()}
	</div>
</div>
{#if opened && (detail || rows)}
	{#if detail}
		<div class="opened" class:part role="row">
			<div class="detail" role="cell">{@render detail()}</div>
		</div>
	{/if}
	{@render rows?.()}
{/if}

<style>
	.task-row,
	.opened {
		display: grid;
		grid-column: 1 / -1;
		grid-template-columns: subgrid;
		align-items: center;
		color: var(--sift-ink-3);
		font: var(--text-data);
	}

	.task-row {
		min-block-size: var(--touch-target);
		border-block-start: 1px solid var(--sift-line);
	}

	.task-row.compact {
		min-block-size: var(--control-height);
	}

	/* A part belongs to the row above it, so no line stands between them. */
	.task-row.part {
		min-block-size: var(--space-8);
		border-block-start: 0;
	}

	.name {
		display: flex;
		align-items: center;
		min-inline-size: 0;
	}

	.caret {
		display: inline-flex;
		flex: none;
		justify-content: flex-start;
		inline-size: var(--space-6);
	}

	/* The arrow's glyph stands on the table's own edge, its press reaching past it. */
	.caret :global(.btn) {
		margin-inline-start: calc((16px - var(--control-height)) / 2);
	}

	.words {
		min-inline-size: 0;
		color: var(--sift-ink);
		font: var(--text-body);
		overflow-wrap: anywhere;
	}

	.part .words {
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	/* The mark rides with the name's last word, its press reaching past the column's edge, and never
	   opens a line. */
	.about {
		display: inline-flex;
		vertical-align: middle;
		margin-block: calc(-1 * var(--space-2));
		margin-inline: calc(-1 * var(--space-1)) calc(-1 * var(--space-2));
	}

	.about :global(button.btn) {
		color: var(--sift-ink-3);
	}

	.state,
	.left,
	.last,
	.when {
		min-inline-size: 0;
	}

	.state {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-half) var(--space-2);
		padding-block: var(--space-1);
	}

	/* One line high: beside a count too long for both, the bar goes to a second line nobody sees,
	   and the count is never cut or broken. */
	.done {
		display: flex;
		flex-wrap: wrap-reverse;
		align-items: center;
		align-content: flex-end;
		justify-content: flex-end;
		gap: var(--space-2);
		block-size: 1lh;
		overflow-block: clip;
		min-inline-size: 0;
		font-variant-numeric: tabular-nums;
	}

	/* One length on every row, so a share reads the same down the column. */
	.bar {
		flex: none;
		inline-size: calc(10 * var(--space-1));
		margin-inline-end: auto;
	}

	.figure {
		flex: none;
		white-space: nowrap;
	}

	.left {
		padding-inline-start: var(--space-2);
		font-variant-numeric: tabular-nums;
	}

	.acts {
		display: flex;
		align-items: center;
		justify-content: flex-end;
		min-inline-size: 0;
	}

	/* The first press starts at one x on every row, whatever stands after it. */
	.presses {
		display: grid;
		flex: 1;
		grid-template-columns: 5.75rem 5.25rem;
		justify-items: start;
	}

	.presses :global(button.btn) {
		padding-inline: var(--space-2);
	}

	.detail {
		grid-column: 1 / -1;
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
		min-inline-size: 0;
		padding-inline-start: var(--space-6);
		padding-block-end: var(--space-3);
		font: var(--text-body-sm);
	}

	@container tasks (max-width: 74.99rem) {
		.wide,
		.bar {
			display: none;
		}

		.presses {
			grid-template-columns: repeat(2, var(--control-height-sm));
		}

		/* The presses are their glyphs alone, each named on the hover. */
		.presses :global(.btn .label) {
			display: none;
		}

		.presses :global(button.btn) {
			inline-size: var(--control-height-sm);
			padding: 0;
		}
	}

	/* Narrower still, the count stands under the state and the time left under the name. */
	@container tasks (max-width: 44.99rem) {
		.name,
		.state {
			grid-row: 1;
		}

		.left,
		.done {
			grid-row: 2;
		}

		.left {
			grid-column: 1;
			padding-inline-start: var(--space-6);
		}

		.done {
			grid-column: 2;
			justify-content: flex-start;
		}

		.acts {
			grid-row: 1;
			grid-column: 3;
		}

		.left:empty,
		.done:not(:has(.figure)) {
			display: none;
		}

		.task-row {
			row-gap: var(--space-1);
			padding-block: var(--space-1);
		}
	}

	/* A phone: the name and its dots, the state and its count, the bar, then the times. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.task-row,
		.task-row.part {
			position: relative;
			grid-template-columns: minmax(0, 1fr) auto;
			grid-template-areas: 'name name' 'state done' 'bar bar' 'left last';
			column-gap: var(--space-4);
			row-gap: var(--space-2);
			padding-block: var(--space-1) var(--space-3);
		}

		.task-row.part {
			padding-inline-start: var(--space-6);
		}

		.name {
			grid-area: name;
			min-block-size: var(--touch-target);
			padding-inline-end: var(--touch-target);
		}

		.task-row:has(.needed) .name {
			padding-inline-end: calc(3.5 * var(--touch-target));
		}

		.state {
			grid-area: state;
			padding-block: 0;
		}

		/* The bar takes a line of its own under the count. */
		.done {
			display: contents;
		}

		.figure {
			grid-area: done;
			justify-self: end;
		}

		.bar {
			display: block;
			grid-area: bar;
			inline-size: auto;
			margin: 0;
		}

		.left {
			grid-area: left;
			padding: 0;
		}

		.last {
			display: block;
			grid-area: last;
			justify-self: end;
		}

		/* With no count, when it last ran stands beside the state. */
		.task-row:not(.counted) .last {
			grid-area: done;
		}

		.left:empty,
		.last:empty,
		.state:empty,
		.when {
			display: none;
		}

		.acts {
			grid-area: auto;
			position: absolute;
			inset-block-start: var(--space-1);
			inset-inline-end: 0;
		}

		.opened {
			display: block;
		}

		/* A part with nothing under it has no arrow to keep a place for. */
		.part .caret:empty {
			display: none;
		}
	}
</style>
