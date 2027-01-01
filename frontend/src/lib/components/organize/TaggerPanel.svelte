<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import CreatesList from '$lib/components/organize/CreatesList.svelte';
	import MatchRow from '$lib/components/organize/MatchRow.svelte';
	import { answered } from '$lib/organize/organize.svelte';
	import { saveProblem } from '$lib/entity/records.svelte';
	import {
		apply,
		PAGE,
		problemFrom,
		refuse,
		waiting,
		wouldCreate,
		wouldWrite,
		type Match,
		type Answer,
		toSettle,
		matchKey,
		type Missing,
		rowKey
	} from '$lib/entity/tagger.svelte';
	import { page as address } from '$app/state';
	import { onDestroy, untrack } from 'svelte';
	import { anchorIn, rememberAnchor } from '$lib/grid/anchor';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import type { OnTools } from '$lib/components/organize/OrganizeHeader.svelte';
	import type { OnPaging } from '$lib/components/common/Pager.svelte';
	import type { MatchState } from '$lib/entity/tagger.svelte';
	import { GREYED } from '$lib/tips/greyed';

	let { onpaging, ontools }: { onpaging?: OnPaging; ontools?: OnTools } = $props();

	const paging = new CardPaging(PAGE);
	const path = address.url.pathname;
	let arriving = true;

	const show = $derived<MatchState>(
		address.url.searchParams.get('show') === 'answered' ? 'answered' : 'waiting'
	);

	$effect(() => {
		ontools?.(stateChips);
	});
	onDestroy(() => {
		ontools?.(null);
		onpaging?.(null);
	});

	let items = $state<Match[]>([]);
	let answeredFiles = $state(0);
	let total = $state(0);
	let loading = $state(true);
	let failed = $state<string | null>(null);
	let busy = $state(false);
	let making = $state<Missing[]>([]);
	let answers = $state<Record<string, Record<string, Answer>>>({});
	let left = $state<Set<string>>(new Set());

	const chosen = $derived(items.filter((one) => !left.has(matchKey(one))));
	const creates = $derived(wouldCreate(chosen));
	const writes = $derived(wouldWrite(chosen, making));

	let drawnFor: MatchState | null = null;
	$effect(() => {
		void paging.offset;
		void paging.size;
		const state = show;
		if (arriving) {
			arriving = false;
			drawnFor = state;
			paging.arrive(untrack(() => anchorIn(address.url)));
		} else if (state !== drawnFor) {
			drawnFor = state;
			if (untrack(() => paging.restart())) return;
		}
		untrack(() => void load());
	});

	$effect(() => {
		onpaging?.(
			paging.asPager(
				items.length,
				total,
				show === 'answered' ? 'answered matches' : 'matches to review'
			)
		);
	});

	async function load() {
		failed = null;
		const state = show;
		try {
			const page = await paging.fill(
				state,
				() => items,
				(query) => {
					loading = true;
					return waiting(query, state);
				},
				(answer) => ({ rows: answer.matches, total: answer.total, offset: answer.offset ?? 0 })
			);
			if (page === null) return;
			items = page.rows;
			total = page.total;
			if (page.answer) {
				answeredFiles = page.answer.answered;
				left = new Set();
			}
			paging.land(page.offset);
			const first = items[0];
			rememberAnchor(address.url, path, first ? matchKey(first) : null, page.offset);
		} catch (error) {
			failed = saveProblem(error, "Sift couldn't load the matches. Reload the page to try again.");
		} finally {
			loading = false;
		}
	}

	function answer_(one: Match, field: string, answer: Answer) {
		answers = {
			...answers,
			[matchKey(one)]: { ...(answers[matchKey(one)] ?? {}), [field]: answer }
		};
	}

	function toggle(one: Match) {
		const next = new Set(left);
		if (next.has(matchKey(one))) next.delete(matchKey(one));
		else next.add(matchKey(one));
		left = next;
	}

	async function confirm() {
		if (chosen.length === 0) return;
		busy = true;
		failed = null;
		try {
			await apply(
				chosen,
				making.filter((row) => creates.some((one) => rowKey(one) === rowKey(row))),
				toSettle(chosen, answers)
			);
			answered.stamp = Date.now();
			await load();
		} catch (error) {
			failed = problemFrom(error);
		} finally {
			busy = false;
		}
	}

	async function decline() {
		if (chosen.length === 0) return;
		busy = true;
		failed = null;
		try {
			await refuse(chosen);
			answered.stamp = Date.now();
			await load();
		} catch (error) {
			failed = problemFrom(error);
		} finally {
			busy = false;
		}
	}
</script>

<section class="pile" aria-label="Files recognized by a stash-box">
	<Problem message={failed} />

	{#if loading && items.length === 0}
		<PanelLoading of="rows" />
	{:else if items.length === 0 && !failed}
		<Empty
			scope="page"
			icon="shoppingmode"
			title={show === 'answered'
				? 'No answered matches yet'
				: answeredFiles > 0
					? 'Up to date'
					: 'Nothing to review'}
		>
			{#if show === 'answered'}
				Matches you've already answered appear here.
			{:else if answeredFiles > 0}
				All {counted(answeredFiles)}
				{answeredFiles === 1 ? 'file' : 'files'} a stash-box recognized
				{answeredFiles === 1 ? 'has' : 'have'} been answered.
				<a href="/browse?enriched=stash">See them in Browse</a>.
			{:else}
				Possible matches from your stash-boxes appear here. Turn on lookups in
				<SettingLink section="stash-boxes" setting="stash_boxes.scan">
					Settings > Stash-boxes
				</SettingLink> first.
			{/if}
		</Empty>
	{:else}
		<ul class="rows">
			{#each items as one (matchKey(one))}
				{@const taken = !left.has(matchKey(one))}
				{@const match = one}
				<MatchRow
					{match}
					{taken}
					settled={show === 'answered'}
					ontoggle={() => toggle(one)}
					answers={answers[matchKey(one)] ?? {}}
					onanswer={(field, answer) => answer_(one, field, answer)}
				/>
			{/each}
		</ul>

		{#if show === 'waiting'}
			{#if creates.length > 0}
				<CreatesList names={creates} bind:chosen={making} />
			{/if}

			<footer class="settle">
				<p class="tally">
					{counted(chosen.length)} of {counted(items.length)} selected. <strong>{writes}</strong>
					{writes === 1 ? 'field' : 'fields'} would be saved{creates.length > 0
						? `, and ${making.length} of ${creates.length} new entries created`
						: ''}.
					{#if total > items.length}
						<span class="quiet">{counted(total)} matches waiting in all.</span>
					{/if}
				</p>

				<div class="verbs">
					<Hint onlyWhy heading="Apply" sentence={chosen.length > 0 ? '' : GREYED.nothingSelected}>
						<Button
							type="button"
							tone="primary"
							{busy}
							disabled={chosen.length === 0}
							onclick={confirm}
						>
							Apply to {chosen.length}
							{chosen.length === 1 ? 'file' : 'files'}
						</Button>
					</Hint>
					<Hint
						onlyWhy
						heading="Discard"
						sentence={chosen.length > 0 ? '' : GREYED.nothingSelected}
					>
						<Button
							type="button"
							tone="quiet"
							disabled={busy || chosen.length === 0}
							onclick={decline}
						>
							Discard
						</Button>
					</Hint>
				</div>
			</footer>
		{/if}
	{/if}
</section>

{#snippet stateChips()}
	<span class="states">
		<Chip shape="square" tone={show === 'waiting' ? 'accent' : 'quiet'} href="/organize/tagger">
			Waiting
		</Chip>
		<Chip
			shape="square"
			tone={show === 'answered' ? 'accent' : 'quiet'}
			href="/organize/tagger?show=answered"
		>
			Answered
		</Chip>
	</span>
{/snippet}

<style>
	.states {
		display: inline-flex;
		gap: var(--space-2);
	}

	.pile {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
	}

	.rows {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.settle {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		padding: var(--space-4);
		border: 1px solid var(--sift-line);
		background: var(--sift-surface-2);
		position: sticky;
		bottom: 0;
	}

	.tally {
		margin: 0;
		color: var(--sift-ink);
		font: var(--text-body-sm);
	}

	.verbs {
		display: flex;
		gap: var(--space-2);
	}
</style>
