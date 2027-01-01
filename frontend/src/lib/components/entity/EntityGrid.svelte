<script lang="ts">
	import CardSkeleton from '$lib/components/common/CardSkeleton.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import { rememberRoom, rememberedRoom } from '$lib/shell/remembered.svelte';
	import { cardsToFill, rowsToFill } from '$lib/components/common/to-fill';
	import type { Snippet } from 'svelte';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageAbove from '$lib/components/shell/PageAbove.svelte';
	import NextFilesFailed from '$lib/components/NextFilesFailed.svelte';
	import type { IconName } from '$lib/design/icons';
	import type { CardPaging } from '$lib/grid/cards.svelte';
	import { gridSize } from '$lib/grid/grid.svelte';
	import { cardWidthForStep } from '$lib/grid/justify';

	interface Props {
		title: string;
		crumbs?: Crumb[];
		icon: IconName;
		empty: string;
		emptyAction?: Snippet;
		drawn: number;
		total?: number;
		loading?: boolean;
		page?: string | null;
		failed?: string | null;
		failure?: unknown;
		held?: boolean;
		beside?: Snippet;
		titleHidden?: boolean;
		status?: Snippet;
		above?: Snippet;
		controls?: Snippet;
		lede?: Snippet;
		children: Snippet;
		pager?: Snippet;
		measure?: (element: HTMLElement) => (() => void) | void;
		cardHolds?: 'line' | 'answers';
		room?: string;
		floating?: Snippet;
		inside?: boolean;
		rows?: boolean;
		joined?: Pick<CardPaging, 'joins' | 'failed' | 'again'>;
		noun?: string;
		indexed?: boolean;
	}

	let {
		title,
		icon,
		beside,
		titleHidden = false,
		status,
		above,
		crumbs,
		empty,
		emptyAction,
		drawn,
		total,
		loading = false,
		page,
		failed = null,
		failure,
		held = false,
		controls,
		lede,
		children,
		pager,
		measure,
		cardHolds,
		room,
		floating,
		inside = false,
		rows = false,
		joined,
		noun = 'files',
		indexed = false
	}: Props = $props();

	const counted = $derived(total ?? drawn);

	const chosenWidth = $derived(cardWidthForStep(gridSize.step));

	const NARROWEST = 200;
	const CARD_SHAPE = 3 / 2;
	const ROW_HEIGHT = 64;
	let wallBox = $state<HTMLElement>();
	const cardRoom = $derived(
		room === undefined ? null : (rememberedRoom(`wall.${room}`)?.[0] ?? null)
	);
	$effect(() => {
		const first = drawn > 0 ? wallBox?.firstElementChild : null;
		if (room !== undefined && first instanceof HTMLElement && first.offsetHeight > 0)
			rememberRoom(`wall.${room}`, first.offsetHeight);
	});

	const waiting = $derived(
		rows ? rowsToFill(ROW_HEIGHT) : cardsToFill(chosenWidth ?? NARROWEST, CARD_SHAPE)
	);
</script>

{#snippet wall()}
	{#if failed}
		<Problem {failure} message={failed} />
	{:else if loading && drawn === 0}
		<Loading>
			<div
				class="wall"
				class:rows
				class:sized={chosenWidth !== null}
				class:indexed
				style:--card-width={chosenWidth === null ? undefined : `${chosenWidth}px`}
				style:--card-room={cardRoom === null ? undefined : `${cardRoom}px`}
			>
				{#each Array.from({ length: waiting }, (_, at) => at) as at (at)}
					<CardSkeleton shape={rows ? 'row' : 'card'} more={cardHolds} />
				{/each}
			</div>
		</Loading>
	{:else if drawn === 0}
		<Empty scope="page" {icon} action={emptyAction}>{empty}</Empty>
	{:else}
		<div
			class="wall"
			role="list"
			class:rows
			class:sized={chosenWidth !== null}
			class:held
			class:joined={joined?.joins}
			class:indexed
			inert={held}
			aria-busy={held || undefined}
			style={chosenWidth === null ? undefined : `--card-width: ${chosenWidth}px`}
			{@attach (element) => measure?.(element)}
			bind:this={wallBox}
		>
			{@render children()}
		</div>
		{#if joined?.failed === 'after'}
			<NextFilesFailed {noun} onagain={() => joined.again()} />
		{/if}
	{/if}
{/snippet}

{#if inside}
	{@render wall()}
{:else}
	<PageFrame
		{crumbs}
		arrival={() => (page !== undefined ? page : loading ? null : 'drawn')}
		footer={pager}
		{floating}
	>
		{#snippet header()}
			{#if above}
				<PageAbove>{@render above()}</PageAbove>
			{/if}
			<PageHeader
				{title}
				{icon}
				count={counted}
				{beside}
				{titleHidden}
				{status}
				{controls}
				{lede}
				lettered={indexed}
			/>
		{/snippet}

		{@render wall()}
	</PageFrame>
{/if}

<style>
	.wall {
		padding-block-start: var(--space-1);
		--card-floor: 260px;
		/* quirk: An undefined custom property makes the browser throw away the whole declaration that reads it */
		--card-width: var(--card-floor);
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(min(var(--card-floor), 100%), 1fr));
		gap: var(--space-4);
	}

	.wall.sized {
		grid-template-columns: repeat(auto-fill, minmax(min(var(--card-width), 100%), 1fr));
	}

	.wall {
		transition: opacity var(--dur-fast) var(--ease);
	}

	.wall.held {
		opacity: 0.6;
		transition: opacity var(--dur-base) var(--ease) var(--dur-fast);
	}

	.wall.joined {
		overflow-anchor: none;
	}

	.wall.indexed {
		padding-inline-end: var(--space-5);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.wall,
		.wall.sized {
			grid-template-columns: repeat(2, minmax(0, 1fr));
			gap: var(--space-3);
		}

		.wall.rows {
			grid-template-columns: minmax(0, 1fr);
			gap: 0;
		}
	}
	@media (pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px) {
		.wall:not(.rows),
		.wall.sized:not(.rows) {
			grid-template-columns: repeat(5, minmax(0, 1fr));
		}
	}
</style>
