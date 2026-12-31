<script lang="ts">
	/* NOT ON THE GALLERY: it reads this install's real past swaps, and each opens its real receipt and its Undo. */
	/*
	 * The Swaps page's past swaps: every swap that has ended, newest first, a few at a time. Each
	 * row says when, with whom, which way, how many files and how much, how it ended and whether it
	 * was undone; its press opens the receipt under it, the same card History opens, with its Undo.
	 */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import {
		Button,
		DataRow,
		DataRows,
		Empty,
		FirstFew,
		Loading,
		Problem,
		RowSkeleton,
		ShowMore,
		Tooltip
	} from '$lib/components/common';
	import type { Column } from '$lib/components/common/DataRows.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { headlineWords, deviceWords } from './receipt';
	import SwapReceipt from './SwapReceipt.svelte';
	import { pastSwaps, type PastSwap } from './swap';
	import { filesSaid } from '$lib/entity/entity-counts';
	import { size } from '$lib/library/facts';
	import { readTo } from '$lib/api/read-to';
	import { WalkingPace, jobChanges, whenChanged } from '$lib/library/changes.svelte';
	import { exactly } from '$lib/shell/when';
	import { SWAPS_SECTION } from '$lib/swap/swaps-page';
	import SettingGroup from '$lib/settings-ui/SettingGroup.svelte';
	import { COPY as PANE } from '$lib/settings-ui/Swaps.search';

	const COPY = PANE.past;

	/** How many past swaps one read from the server holds. */
	const PAGE = 25;

	let swaps = $state<PastSwap[] | null>(null);
	let total = $state(0);
	let problem = $state<string | null>(null);
	/* The receipt open under its row: one at a time, as a long list reads best. */
	let open = $state<string | null>(null);
	/* The newest few, and the next few a press; a page is read when a step reaches past it. */
	const steps = new FirstFew(() => total, {
		held: () => swaps?.length ?? 0,
		fetch: () => read(swaps?.length ?? 0, PAGE)
	});
	const shown = $derived(steps.of(swaps ?? []));

	/** Reads `count` from `start`: from the top it replaces what is held, past it adds on. */
	async function read(start: number, count: number): Promise<void> {
		try {
			const page = await readTo(
				async (offset, limit) => {
					const answer = await pastSwaps(offset, limit);
					return { items: answer.swaps, total: answer.total };
				},
				(one) => one.session_id,
				start + count,
				{ from: start }
			);
			swaps = start === 0 ? page.items : [...(swaps ?? []), ...page.items];
			total = page.total;
			problem = null;
		} catch (error) {
			problem = faultOr(error, COPY.cannotLoad);
		}
	}

	onMount(() => void read(0, PAGE));
	/* A swap ending is a task ending: what is held is read again, and stays drawn until it is.
	   At a pace, since every other task rings the same bell. */
	whenChanged(jobChanges, new WalkingPace(() => read(0, Math.max(PAGE, swaps?.length ?? 0))));

	/* Which way the files went, from this side. */
	function wayOf(one: PastSwap): string {
		if (one.two_way && !one.only) return COPY.both;
		const sent = one.only ? one.only === 'send' : one.role === 'host';
		return sent ? COPY.sent : COPY.received;
	}

	/* The files and their size, both ways added up for an exchange. */
	function moved(one: PastSwap): string {
		const files = one.files + one.back_files;
		const bytes = size(one.bytes + one.back_bytes);
		return bytes && files > 0 ? `${filesSaid(files)}, ${bytes}` : filesSaid(files);
	}

	const COLUMNS: Column[] = [
		{ id: 'when', width: '11rem' },
		{ id: 'who', width: 'minmax(0, 1fr)' },
		{ id: 'moved', width: '12rem', align: 'end' },
		{ id: 'how', width: '14rem' }
	];
	const PHONE_COLUMNS: Column[] = [{ id: 'who', width: 'minmax(0, 1fr)' }];

	/* The device by the name given it here, else its id; the id in full is the name's tooltip. */
	function nameOf(one: PastSwap): string {
		return one.device_name ?? one.device ?? deviceWords(one);
	}
</script>

<SettingGroup id={SWAPS_SECTION.past} heading={COPY.heading} help={COPY.help}>
	<Problem message={problem} />
	{#if swaps === null}
		{#if !problem}<Loading scope="part" label={COPY.heading}>
				<RowSkeleton
					edges
					rows={4}
					columns={phoneWidth.yes ? PHONE_COLUMNS : COLUMNS}
					cells={{ when: 'figure', who: 'words', moved: 'figure', how: 'figure' }}
					actions="8rem"
				/>
			</Loading>{/if}
	{:else if swaps.length === 0}
		<Empty icon="swap_horiz" scope="block">{COPY.none}</Empty>
	{:else}
		<DataRows
			items={shown}
			key={(one: PastSwap) => one.session_id}
			label={COPY.heading}
			columns={phoneWidth.yes ? PHONE_COLUMNS : COLUMNS}
			actions="8rem"
			edges
		>
			{#snippet row(one: PastSwap)}
				{#snippet when()}<span class="figure">{exactly(one.started_at)}</span>{/snippet}
				{#snippet who()}
					<span class="who">
						<Tooltip label={deviceWords(one)}><span class="name">{nameOf(one)}</span></Tooltip>
						<span class="context">{wayOf(one)}</span>
						{#if phoneWidth.yes}
							<span class="context">{exactly(one.started_at)}, {moved(one)}</span>
							<span class="context">{headlineWords(one)}</span>
						{/if}
					</span>
				{/snippet}
				{#snippet amount()}<span class="figure">{moved(one)}</span>{/snippet}
				{#snippet how()}
					<span class="context">
						{headlineWords(one)}{#if one.undone}. {COPY.undone}{/if}
					</span>
				{/snippet}
				{#snippet press()}
					<Button
						aria-expanded={open === one.session_id}
						onclick={() => (open = open === one.session_id ? null : one.session_id)}
					>
						{open === one.session_id ? COPY.close : COPY.open}
					</Button>
				{/snippet}
				<DataRow
					cells={{ when, who, moved: amount, how }}
					actions={press}
					expanded={open === one.session_id}
				>
					{#snippet expansion()}
						{#if open === one.session_id}
							<div class="receipt"><SwapReceipt sessionId={one.session_id} /></div>
						{/if}
					{/snippet}
				</DataRow>
			{/snippet}
		</DataRows>
		<ShowMore of={steps} noun={COPY.noun} />
	{/if}
</SettingGroup>

<style>
	.who {
		display: flex;
		flex-direction: column;
	}

	.name {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.context {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.figure {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	/* A swap's receipt, the card itself, under the row it is about, as History opens it. */
	.receipt {
		margin-block-start: var(--space-2);
		white-space: normal;
	}
</style>
