<script lang="ts">
	/* NOT ON THE GALLERY: it reads this install's real past swaps, and each opens its real receipt and its Undo. */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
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

	const PAGE = 25;

	let swaps = $state<PastSwap[] | null>(null);
	let total = $state(0);
	let problem = $state<string | null>(null);
	let open = $state<string | null>(null);
	const steps = new FirstFew(() => total, {
		held: () => swaps?.length ?? 0,
		fetch: () => read(swaps?.length ?? 0, PAGE)
	});
	const shown = $derived(steps.of(swaps ?? []));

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
	whenChanged(jobChanges, new WalkingPace(() => read(0, Math.max(PAGE, swaps?.length ?? 0))));

	function wayOf(one: PastSwap): string {
		if (one.two_way && !one.only) return COPY.both;
		const sent = one.only ? one.only === 'send' : one.role === 'host';
		return sent ? COPY.sent : COPY.received;
	}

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

	.receipt {
		margin-block-start: var(--space-2);
		white-space: normal;
	}
</style>
