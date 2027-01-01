<script lang="ts">
	import { ApiError } from '$lib/api/client';
	import Button from '$lib/components/common/Button.svelte';
	import CardSkeleton from '$lib/components/common/CardSkeleton.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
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

	const found = $derived<Board | null>(heldBoard.found);
	let failed = $state(false);
	let failure: unknown = $state(null);
	let refused = $state(false);

	const ready = $derived(found !== null || failed || refused);
	const queues = $derived(found?.queues ?? []);
	const cards = $derived(bandsOf(queues).flatMap((band) => band.cards));
	const PILES = 7;
	const EMPTY_NEXT =
		'New items appear here as you import files, such as a folder named after a Person or ' +
		'a face Sift thinks it recognizes.';
	const EMPTY_SENTENCE = `There's nothing to review. ${EMPTY_NEXT}`;
	const nothingWaiting = $derived(
		queues.every((one) => one.band !== 'decision' || one.count === 0)
	);

	const mine = Symbol('organize-board');

	$effect(() => {
		screenBar.publish(mine, {
			filterable: "You can't change this on Organize",
			resizable: 'Faces only have one size here',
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

	$effect(() => {
		answered.stamp;
		void load();
	});

	reloadOnLibraryChange(() => load());
	whenChanged(settingChanges, () => void load());
</script>

<svelte:head><title>Organize</title></svelte:head>

<PageFrame>
	{#snippet header()}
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
					<Empty scope="block">Nothing needs your input right now. {EMPTY_NEXT}</Empty>
				</div>
			{/if}
		{/if}

		{#if cards.length > 0}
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
	.finished {
		margin-block-end: var(--space-4);
	}
</style>
