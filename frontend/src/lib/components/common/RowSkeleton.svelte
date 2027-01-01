<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'RowSkeleton',
		category: 'composition',
		role: 'the rows of a list before they arrive, each part in its own column',
		basis: 'composes:DataRows,DataRow,Skeleton',
		states: ['in columns', 'without columns', 'one line', 'a setting']
	} satisfies DesignEntry;

	export type RowBone = 'tick' | 'mark' | 'words' | 'stacked' | 'chip' | 'figure' | 'press';
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is no skeleton in it, and nothing here is pressed. */

	import DataRow from './DataRow.svelte';
	import DataRows, { type Column } from './DataRows.svelte';
	import Skeleton from './Skeleton.svelte';

	interface Props {
		rows?: number;
		columns?: readonly Column[];
		cells?: Record<string, RowBone>;
		actions?: string;
		folds?: boolean;
		edges?: boolean;
		lead?: RowBone;
		ends?: readonly RowBone[];
		lines?: 1 | 2;
		fine?: boolean;
		look?: 'list' | 'setting';
		foot?: boolean;
		fact?: boolean;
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

	.setting {
		display: flex;
		align-items: flex-start;
		gap: var(--space-6);
		padding-block: var(--space-4);
	}

	.foot {
		display: grid;
		align-items: center;
		inline-size: 30%;
		block-size: 1lh;
		margin-block-start: var(--space-2);
		font: var(--text-body-sm);
	}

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
