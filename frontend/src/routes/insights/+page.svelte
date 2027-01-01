<script lang="ts">
	import { goto } from '$app/navigation';
	import { stillHere } from '$lib/shell/still-here';
	import { toasts } from '$lib/shell/toasts.svelte';

	import Button from '$lib/components/common/Button.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { PeriodAnswer } from '$lib/components/insights/answer.svelte';
	import Board from '$lib/components/insights/board/Board.svelte';
	import { skeletonOf, tilesOf } from '$lib/components/insights/board/tiles';
	import PeriodBar from '$lib/components/insights/PeriodBar.svelte';
	import RecapAnnouncement from '$lib/components/insights/RecapAnnouncement.svelte';
	import RecapHeads from '$lib/components/insights/RecapHeads.svelte';
	import {
		INSIGHTS_PATH,
		STATS_PATH,
		addressOf,
		type Place
	} from '$lib/components/insights/period';
	import { DECK_WORDS, INSIGHTS_WORDS, STATS_WORDS } from '$lib/components/insights/words';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { onAssetStateChange, reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { periodKey, recapShelf } from '$lib/library/recaps.svelte';

	let { data }: { data: Place } = $props();

	const RECAPS_NAMED = 6;

	const read = new PeriodAnswer(() => data);
	reloadOnLibraryChange(() => read.reread());
	onAssetStateChange(() => void read.reread());
	const answer = $derived(read.answer);
	const failed = $derived(read.failed);
	const loading = $derived(read.loading);

	const tiles = $derived(answer ? tilesOf(answer) : skeletonOf(data.period));
	const ground = $derived(
		(answer?.blocks.find((block) => block.id === 'most_viewed')?.lists ?? [])
			.flatMap((list) => list.rows.map((row) => row.cover ?? ''))
			.filter((cover) => cover.startsWith('/api/assets/'))
	);
	const statsAt = (block: string) => `${addressOf(data, STATS_PATH)}#${block}`;

	const deck = $derived(data.period === 'all' ? null : DECK_WORDS[data.period]);
	const see = $derived(deck && (answer?.today_is_live && deck.today ? deck.today : deck.see));

	const noDeck = $derived.by(() => {
		if (!phoneWidth.yes || answer === null || deck === null || !recapShelf.loaded) return '';
		return recapShelf.of(periodKey(answer.period, answer.from) ?? '') ? '' : deck.none;
	});

	const here = stillHere(() => addressOf(data, INSIGHTS_PATH));

	async function openDeck(): Promise<void> {
		if (answer === null || deck === null) return;
		const asked = addressOf(data, INSIGHTS_PATH);
		const { period, from } = answer;
		await recapShelf.load();
		const recap = recapShelf.of(periodKey(period, from) ?? '');
		if (here(asked)) {
			if (recap) await goto(`/insights/recaps/${encodeURIComponent(recap.id)}`);
			else toasts.show(deck.none);
		}
	}
</script>

<svelte:head><title>{INSIGHTS_WORDS.title}</title></svelte:head>

{#snippet stats()}
	<div class="presses">
		{#if deck}
			{#if noDeck && see}
				<Hint onlyWhy heading={see} sentence={noDeck}>
					<Button tone="secondary" disabled>{see}</Button>
				</Hint>
			{:else}
				<Button tone="secondary" onclick={() => void openDeck()}>{see}</Button>
			{/if}
		{/if}
		<Button tone="secondary" onclick={() => void goto(addressOf(data, STATS_PATH))}>
			{STATS_WORDS.title}
		</Button>
	</div>
{/snippet}

<PageFrame>
	{#snippet header()}
		<PageHeader title={INSIGHTS_WORDS.title} icon="insights">
			{#snippet lede()}{INSIGHTS_WORDS.headLine}{/snippet}
		</PageHeader>
	{/snippet}
	{#snippet tools()}
		<PeriodBar place={data} {answer} {loading} path={INSIGHTS_PATH} after={stats} />
	{/snippet}

	<div class="insights">
		<RecapAnnouncement />

		{#if failed}
			<Problem failure={read.failure} message={INSIGHTS_WORDS.failed} />
		{:else}
			<Board {tiles} {statsAt} {ground} stale={loading && answer !== null} />
		{/if}

		<section aria-labelledby="insights-recaps">
			<SectionHeading id="insights-recaps">{INSIGHTS_WORDS.recaps}</SectionHeading>
			<RecapHeads limit={RECAPS_NAMED} />
		</section>
	</div>
</PageFrame>

<style>
	.insights {
		display: flex;
		flex-direction: column;
		gap: var(--space-8);
	}

	.presses {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}
</style>
