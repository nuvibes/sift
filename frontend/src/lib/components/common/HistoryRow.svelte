<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';
	import { exactly } from '$lib/shell/when';

	export const design = {
		name: 'HistoryRow',
		category: 'composition',
		role: 'one thing that happened to something, as a mark, a sentence, a time and a way back',
		basis: 'composes:Button,HistorySentence',
		states: [
			'yours',
			"another user's",
			'automatic',
			'undoable',
			'undone',
			'unrecorded time',
			'names something',
			'stands for a whole press'
		]
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is nothing here for a component library to own. */

	import Button from './Button.svelte';
	import HistorySentence from './HistorySentence.svelte';
	import Tooltip from './Tooltip.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import {
		BY_YOU,
		markOf,
		markWords,
		sinceOf,
		spanText,
		type HistoryEvent,
		type HistoryLink,
		type Own
	} from './history';

	interface Props {
		event: HistoryEvent;
		onundo?: (event: HistoryEvent) => void;
		undoing?: boolean;
		own?: Own;
		pressFiles?: (eventId: string, offset: number) => Promise<readonly HistoryLink[]>;
	}

	let { event, onundo, undoing = false, own, pressFiles }: Props = $props();

	const files = $derived.by(() => {
		const press = event.press;
		if (!press || !event.files || !pressFiles) return null;
		return { of: press, total: event.files, more: (offset: number) => pressFiles(press, offset) };
	});

	const canUndo = $derived(event.undo !== null && !event.reversed && onundo !== undefined);

	const means = $derived(markWords(event));

	const more = $derived(event.reversed ? '' : (event.more ?? ''));
	const morePieces = $derived(event.reversed ? [] : (event.more_pieces ?? []));
</script>

<div class="history-row">
	<Tooltip label={means}>
		<span class="mark" class:mine={event.actor === BY_YOU} role="img" aria-label={means}>
			<Icon name={markOf(event.kind, event.via, event.how)} size={14} />
		</span>
	</Tooltip>

	<div class="said">
		<div class="what" class:taken-back={event.reversed}>
			<HistorySentence
				pieces={event.pieces}
				what={event.what}
				detail={event.detail}
				quiet={event.reversed}
				{own}
				away={event.away ?? null}
				{files}
			/>
		</div>
		{#if morePieces.length > 0}
			<p class="more"><HistorySentence pieces={morePieces} {own} /></p>
		{:else if more}
			<p class="more">{more}</p>
		{/if}
		<p class="when">
			{#if event.at !== null}
				<Tooltip label={exactly(event.at)}>
					<span class="moment">{spanText(event.at, sinceOf(event))}</span>
				</Tooltip>
			{:else}
				<span class="moment unrecorded">{spanText(event.at, sinceOf(event))}</span>
			{/if}
			{#if event.reversed}
				<span class="reversed">Undone</span>
			{/if}
		</p>
	</div>

	{#if canUndo}
		<Button icon="undo" tone="ghost" busy={undoing} onclick={() => onundo?.(event)}>Undo</Button>
	{/if}
</div>

<style>
	.history-row {
		display: flex;
		align-items: flex-start;
		gap: var(--space-3);
	}

	.mark {
		display: flex;
		flex: none;
		align-items: center;
		justify-content: center;
		inline-size: var(--space-6);
		block-size: var(--space-6);
		border: 1px solid var(--sift-line);
		border-radius: var(--radius-full);
		background: var(--sift-surface-2);
		color: var(--sift-ink-3);
	}

	.mark.mine {
		border-color: var(--sift-accent);
		background: var(--sift-accent-bg);
		color: var(--sift-accent-text);
	}

	.said {
		flex: 1 1 auto;
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	.what {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink);
	}

	.what.taken-back {
		color: var(--sift-ink-3);
	}

	.more {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.when {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		margin: 0;
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.moment.unrecorded {
		font-style: italic;
	}

	.reversed {
		color: var(--sift-ink-3);
	}
</style>
