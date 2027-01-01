<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'HistoryList',
		category: 'composition',
		role: 'a run of events read down as one thread, oldest at the top',
		basis: 'composes:HistoryRow,Empty',
		states: ['a few', 'one', 'nothing yet']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: a list of rows with a line drawn behind them is layout. */

	import Empty from './Empty.svelte';
	import HistoryRow from './HistoryRow.svelte';
	import type { HistoryEvent, HistoryLink, Own } from './history';

	interface Props {
		events: readonly HistoryEvent[];
		onundo?: (event: HistoryEvent) => void;
		undoing?: string | null;
		own?: Own;
		emptyText?: string;
		pressFiles?: (eventId: string, offset: number) => Promise<readonly HistoryLink[]>;
	}

	let {
		events,
		onundo,
		undoing = null,
		own,
		emptyText = 'No history yet.',
		pressFiles
	}: Props = $props();
</script>

{#if events.length === 0}
	<Empty icon="history" scope="block">{emptyText}</Empty>
{:else}
	<ol class="history-list">
		{#each events as event, index (`${event.kind}-${event.at}-${index}`)}
			<li>
				<HistoryRow
					{event}
					{onundo}
					{own}
					{pressFiles}
					undoing={undoing !== null && event.undo?.id === undoing}
				/>
			</li>
		{/each}
	</ol>
{/if}

<style>
	.history-list {
		position: relative;
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.history-list::before {
		position: absolute;
		inset-block: var(--space-3);
		inset-inline-start: var(--space-3);
		border-inline-start: 1px solid var(--sift-line);
		content: '';
	}

	.history-list li {
		position: relative;
		padding-block: var(--space-2);
	}
</style>
