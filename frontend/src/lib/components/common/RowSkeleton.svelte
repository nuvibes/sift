<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'RowSkeleton',
		category: 'composition',
		role: 'the rows of a list before they arrive, each part in its own column',
		basis: 'composes:DataRows,DataRow,Skeleton',
		states: ['in columns', 'without columns', 'one line', 'a setting']
	} satisfies DesignEntry;

	/** What stands in one cell: a tick, a picture, words, a badge, a figure or a press. */
	export type RowBone = 'tick' | 'mark' | 'words' | 'stacked' | 'chip' | 'figure' | 'press';
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no skeleton in it, and nothing here is pressed. */

	/* The list's own `DataRows` and its own columns with blocks in the cells, so a row that lands is
	 * where its placeholder was. */
	import DataRow from './DataRow.svelte';
	import DataRows, { type Column } from './DataRows.svelte';
	import Skeleton from './Skeleton.svelte';

	interface Props {
		/** How many rows. */
		rows?: number;
		/** The list's columns, and what stands in each, by column `id`. */
		columns?: readonly Column[];
		cells?: Record<string, RowBone>;
		/** The list's own tracks and edges, as it hands them to `DataRows`. */
		actions?: string;
		folds?: boolean;
		edges?: boolean;
		/** Without columns: what stands before the words, and what stands at the row's end. */
		lead?: RowBone;
		ends?: readonly RowBone[];
		/** How many lines of words a row has. */
		lines?: 1 | 2;
		/** The second line is small print (a path). */
		fine?: boolean;
		/** `setting` is a pane's `LabelledRow`: a name, its help and a control. */
		look?: 'list' | 'setting';
		/** A setting with a line under its help (a note, or its "More about this"), as most have. */
		foot?: boolean;
		/** A setting whose control is a fact (a version): on a phone it stands under the words. */
		fact?: boolean;
		/** How tall a row of the list stood last time, in pixels, where the list keeps that. */
		room?: number | null;
	}

	let {
		rows = 12,
		columns,
		cells = {},
		actions,
		folds = false,
		edges = false,
		lead,
		ends = [],
		lines = 2,
		fine = false,
		look = 'list',
		foot = false,
		fact = false,
		room = null
	}: Props = $props();

	const items = $derived(Array.from({ length: rows }, (_, at) => String(at)));
	const placed = $derived(
		columns && Object.fromEntries(columns.map((one) => [one.id, SNIPPETS()[cells[one.id]]]))
	);

	function SNIPPETS() {
		return { tick, mark, words, stacked, chip, figure, press };
	}
</script>

{#snippet tick()}<span class="bone tick"><Skeleton shape="block" fill /></span>{/snippet}
{#snippet mark()}<span class="bone mark"><Skeleton shape="block" fill /></span>{/snippet}
{#snippet chip()}<span class="bone chip"><Skeleton shape="block" fill /></span>{/snippet}
{#snippet press()}<span class="bone press"><Skeleton shape="block" fill /></span>{/snippet}
{#snippet figure()}<span class="figure"><Skeleton /></span>{/snippet}
{#snippet words()}
	<span class="words" class:fine>
		<span class="name"><Skeleton /></span>
		{#if lines === 2}<span class="under"><Skeleton /></span>{/if}
		{#if foot}<span class="foot"><Skeleton /></span>{/if}
	</span>
{/snippet}

<!-- A narrow list's words, with the row's facts on a line under them. -->
{#snippet stacked()}
	<span class="stacked">
		{@render words()}
		<span class="under-them">{@render chip()}{@render figure()}</span>
	</span>
{/snippet}

<div class="list" aria-hidden="true" inert style:--row-room={room ? `${room}px` : undefined}>
	{#if look === 'setting'}
		{#each items as at (at)}
			<div class="setting" class:footed={foot} class:facted={fact}>
				{@render words()}{@render press()}
			</div>
		{/each}
	{:else}
		<DataRows {items} key={(at) => at} label="Loading" {columns} {actions} {folds} {edges}>
			{#snippet row()}
				{#if placed}
					<DataRow cells={placed} />
				{:else}
					<DataRow>
						<span class="subject">
							{#if lead}{@render SNIPPETS()[lead]()}{/if}
							{@render words()}
						</span>
						{#snippet trailing()}
							{#each ends as end, at (at)}{@render SNIPPETS()[end]()}{/each}
						{/snippet}
					</DataRow>
				{/if}
			{/snippet}
		</DataRows>
	{/if}
</div>

<style>
	.subject {
		display: flex;
		align-items: center;
		gap: var(--space-3);
	}

	.bone {
		display: block;
		flex: none;
		border-radius: var(--radius-sm);
	}

	.tick {
		inline-size: var(--space-5);
		block-size: var(--space-5);
	}

	/* A column's own width where there is one, a glyph's room where there is none. */
	.mark {
		aspect-ratio: 1;
	}

	.subject .mark {
		inline-size: var(--space-6);
	}

	.chip {
		inline-size: calc(2 * var(--space-10));
		block-size: var(--chip-height-sm);
		border-radius: var(--radius-full);
	}

	.press {
		inline-size: calc(2 * var(--space-12));
		block-size: var(--control-height);
		border-radius: var(--radius-md);
	}

	.words {
		display: flex;
		flex: 1;
		flex-direction: column;
		gap: var(--space-half);
		min-inline-size: 0;
	}

	.stacked {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		min-inline-size: 0;
	}

	.under-them {
		display: flex;
		align-items: center;
		gap: var(--space-3);
	}

	/* Each line as tall as the words that land in it, the bone in its middle. */
	.name,
	.under,
	.figure {
		display: grid;
		align-items: center;
		block-size: 1lh;
	}

	.name {
		inline-size: 40%;
		font: var(--text-body);
	}

	.under {
		inline-size: 22%;
		font: var(--text-body-sm);
	}

	.fine {
		gap: 0;
	}

	.fine .under {
		font: var(--text-micro);
	}

	/* A settings row's own inset, and the line between two. */
	.setting {
		display: flex;
		align-items: flex-start;
		gap: var(--space-6);
		padding-block: var(--space-4);
	}

	/* The line under the help stands a step off it, as the row's own does. */
	.foot {
		display: grid;
		align-items: center;
		inline-size: 30%;
		block-size: 1lh;
		margin-block-start: var(--space-2);
		font: var(--text-body-sm);
	}

	/* On a phone the help takes two lines, and the control stands on the line under it. */
	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.footed > .press {
			display: none;
		}

		.footed .under {
			inline-size: 80%;
			block-size: 2lh;
		}

		.footed .foot {
			block-size: var(--touch-target);
			margin-block-start: var(--space-3);
		}

		/* A fact drops under its help, which takes two lines here. */
		.facted {
			flex-direction: column;
			gap: 0;
		}

		.facted .under {
			inline-size: 80%;
			block-size: 2lh;
		}

		.facted > .press {
			block-size: 1lh;
			font: var(--text-body-sm);
		}
	}

	.setting:first-child {
		padding-block-start: var(--space-2);
	}

	.setting + .setting {
		border-block-start: 1px solid var(--sift-line);
	}

	/* No two rows alike, as no two names are. */
	/* A row as tall as the list's rows stood last time. */
	.list :global(.line) {
		min-block-size: var(--row-room, auto);
	}

	.list :global(.line:nth-child(3n + 2) .name) {
		inline-size: 55%;
	}

	.list :global(.line:nth-child(3n) .name) {
		inline-size: 31%;
	}

	.figure {
		inline-size: var(--space-12);
		font: var(--text-data);
	}
</style>
