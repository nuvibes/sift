<script lang="ts">
	/* Organize: what needs you. It shows only what is pending, and is finished when it is empty. */

	import { ApiError } from '$lib/api/client';
	import {
		Button,
		CardSkeleton,
		Empty,
		Loading,
		Problem,
		SettingLink
	} from '$lib/components/common';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import BoardCard from '$lib/components/organize/BoardCard.svelte';
	import CardWall from '$lib/components/organize/CardWall.svelte';
	import { bandsOf } from '$lib/organize/bands';
	import { ADMINS_ONLY } from '$lib/organize/panels';
	import { heldBoard, type Board, answered } from '$lib/organize/organize.svelte';
	import { reloadOnLibraryChange, settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import { session } from '$lib/shell/session.svelte';

	/* Held in a store, so coming back to this screen draws the last board immediately. */
	const found = $derived<Board | null>(heldBoard.found);
	let failed = $state(false);
	let failure: unknown = $state(null);
	/* Refused, apart from failed: a guest's 403 is not worth trying again. */
	let refused = $state(false);

	/* Whether the answer has ARRIVED, held apart from whether it was empty. */
	const ready = $derived(found !== null || failed || refused);
	const queues = $derived(found?.queues ?? []);
	/* The cards: every pile, in the order their bands give, with the records left out
	   (`bandsOf`). */
	const cards = $derived(bandsOf(queues).flatMap((band) => band.cards));
	/* How many piles a board has, for the cards drawn before it is read. */
	const PILES = 7;
	/* What the empty board says after its first words: what would put something here. */
	const EMPTY_NEXT =
		'New questions appear here as files are imported, like a folder named after a person or a ' +
		'face that may be one of your people.';
	const EMPTY_SENTENCE = `Sift has done everything it can for you. ${EMPTY_NEXT}`;
	/* Whether anything is asking: only once every question is counted, and counted at nought. */
	const nothingWaiting = $derived(
		queues.every((one) => one.band !== 'decision' || one.count === 0)
	);

	/* What this screen offers the bar above it: nothing, said in its own words. */
	const mine = Symbol('organize-board');

	$effect(() => {
		screenBar.publish(mine, {
			filterable: 'This screen lists things to review, not files',
			resizable: 'Faces are one size on this screen',
			playable: "Faces are still pictures, so there's nothing to play"
		});
	});

	$effect(() => () => screenBar.release(mine));

	async function load() {
		try {
			await heldBoard.refresh();
			failed = false;
			refused = false;
		} catch (error) {
			if (error instanceof ApiError && (error.status === 401 || error.status === 403)) {
				refused = true;
			} else {
				[failed, failure] = [true, error];
			}
		}
	}

	/* And again whenever anything is decided. */
	$effect(() => {
		answered.stamp;
		void load();
	});

	/* And again whenever a share or a restrict moves. */
	reloadOnLibraryChange(() => load());
	/* And when a feature is turned on or off, which brings its piles or takes them away. */
	whenChanged(settingChanges, () => void load());
</script>

<svelte:head><title>Organize</title></svelte:head>

<!--
	No `measure`: the board is a wall, so a wide screen gets more columns rather than wider margins.
-->
<PageFrame>
	{#snippet header()}
		<!--
			No lede: every card carries its OWN sentence saying what its pile is for (`Queue.purpose`).
		-->
		<!--
			The way to what was decided here: History, showing Decisions, where each line keeps its
			Undo.
		-->
		{#snippet controls()}
			<SettingLink section="tasks" setting="activity.decisions">Decisions</SettingLink>
		{/snippet}
		<PageHeader title="Organize" icon="inbox" controls={session.isAdmin ? controls : undefined} />
	{/snippet}
	{#if !ready}
		<Loading>
			<CardWall board>
				{#each Array.from({ length: PILES }, (_, at) => at) as at (at)}<li>
						<CardSkeleton shape="board" />
					</li>{/each}
			</CardWall>
		</Loading>
	{:else if refused}
		<p class="quiet">{ADMINS_ONLY}</p>
	{:else if failed}
		<Problem {failure} message="Sift couldn't load this page. Try again in a moment." />
	{:else}
		{#if nothingWaiting}
			<!--
				The goal state: this screen is meant to be empty most of the time, so this reads as
				success.
			-->
			{#if cards.length === 0}
				<Empty
					scope="page"
					icon="inbox"
					title="Nothing to review"
					action={session.isAdmin ? decided : undefined}
				>
					{EMPTY_SENTENCE}
				</Empty>
			{:else}
				<div class="finished">
					<Empty scope="block">Nothing needs you right now. {EMPTY_NEXT}</Empty>
				</div>
			{/if}
		{/if}

		{#if cards.length > 0}
			<!-- ONE WALL: the bands ORDER the cards, with no headings between them. -->
			<CardWall label="Organize" board>
				{#each cards as card (card.lead.name)}
					<li><BoardCard {card} /></li>
				{/each}
			</CardWall>
		{/if}
	{/if}
</PageFrame>

{#snippet decided()}
	<Button onclick={() => openSettings('tasks', 'activity.decisions')}>See your decisions</Button>
{/snippet}

<style>
	/* The wall's own gap, so the sentence stands clear of the cards. */
	.finished {
		margin-block-end: var(--space-4);
	}
</style>
