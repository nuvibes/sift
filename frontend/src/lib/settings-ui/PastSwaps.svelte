<script lang="ts">
	/* NOT ON THE GALLERY: it reads this install's real past swaps, and each opens its real receipt and its Undo. */
	/*
	 * Settings > Swaps > Past swaps: every swap that has ended, newest first, a page at a time. Each
	 * row says when, with whom, which way, how many files and how much, how it ended and whether it
	 * was undone; its press opens the receipt under it, the same card History opens, with its Undo.
	 */
	import { onMount } from 'svelte';
	import {
		Button,
		DataRow,
		DataRows,
		Empty,
		Fold,
		Pager,
		Problem,
		Tooltip
	} from '$lib/components/common';
	import type { Column } from '$lib/components/common/DataRows.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { headlineWords, deviceWords } from '$lib/components/swap/receipt';
	import SwapReceipt from '$lib/components/swap/SwapReceipt.svelte';
	import { pastSwaps, type PastSwap } from '$lib/components/swap/swap';
	import { filesSaid } from '$lib/entity/entity-counts';
	import { size } from '$lib/library/facts';
	import { WalkingPace, jobChanges, whenChanged } from '$lib/library/changes.svelte';
	import { exactly } from '$lib/shell/when';
	import SettingGroup from './SettingGroup.svelte';
	import { COPY as PANE } from './Swaps.search';

	const COPY = PANE.past;

	/** How many past swaps one page holds. */
	const PAGE = 25;
	/** How many of the newest are shown before the list is opened in full. */
	const NEWEST = 5;

	let swaps = $state<PastSwap[] | null>(null);
	/* Opened in full by the fold under the newest: a press, never remembered. */
	let all = $state(false);
	const shown = $derived(all ? (swaps ?? []) : (swaps ?? []).slice(0, NEWEST));
	let total = $state(0);
	let offset = $state(0);
	let problem = $state<string | null>(null);
	/* The receipt open under its row: one at a time, as a long list reads best. */
	let open = $state<string | null>(null);

	async function turnTo(at: number): Promise<void> {
		const start = Math.max(0, at);
		try {
			const page = await pastSwaps(start, PAGE);
			swaps = page.swaps;
			total = page.total;
			offset = start;
			problem = null;
		} catch {
			problem = COPY.cannotLoad;
		}
	}

	onMount(() => void turnTo(0));
	/* A swap ending is a task ending: the page shown is read again, and stays drawn until it is.
	   At a pace, since every other task rings the same bell. */
	whenChanged(jobChanges, new WalkingPace(() => turnTo(offset)));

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

<SettingGroup id="swaps.past" heading={COPY.heading} help={COPY.help}>
	<Problem message={problem} />
	{#if swaps === null}
		{#if !problem}<Empty busy scope="block">{COPY.heading}</Empty>{/if}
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
						tone="link"
						size="small"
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
		{#if total > NEWEST}
			<Fold summary={COPY.all(total)} ontoggle={(open: boolean) => (all = open)}>
				{#if total > PAGE}
					<Pager
						{offset}
						shown={swaps.length}
						{total}
						noun={COPY.noun}
						one={COPY.one}
						perPage={PAGE}
						onfirst={() => void turnTo(0)}
						onprevious={() => void turnTo(offset - PAGE)}
						onnext={() => void turnTo(offset + PAGE)}
						onlast={() => void turnTo(Math.floor((total - 1) / PAGE) * PAGE)}
						onjump={(position) => void turnTo(Math.floor((position - 1) / PAGE) * PAGE)}
					/>
				{/if}
			</Fold>
		{/if}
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
