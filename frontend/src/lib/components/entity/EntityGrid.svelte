<script lang="ts">
	import { CardSkeleton, Empty, Loading, Problem } from '$lib/components/common';
	import { rememberRoom, rememberedRoom } from '$lib/shell/remembered.svelte';
	import { cardsToFill, rowsToFill } from '$lib/components/common/to-fill';
	/* The wall of cards and its toolbar: a plain CSS grid, since entities are dozens at one
	   shape and need none of the media grid's virtualising. */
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
		/** The trail above this wall, handed to the frame's band. See `PageFrame.crumbs`. */
		crumbs?: Crumb[];
		/** The rail's glyph for this screen, so the row pressed and the screen opened agree. */
		icon: IconName;
		/**
		 * What to say when there is nothing; per screen, since "nobody yet" is not "nothing
		 * matched".
		 */
		empty: string;
		/** The one press that ends an empty wall. */
		emptyAction?: Snippet;
		/** How many cards this page draws now; not the total, which lags a new row. */
		drawn: number;
		/** How many there are altogether, for the title's badge; defaults to `drawn`. */
		total?: number;
		loading?: boolean;
		/** The page as asked for; the entrance replays only when it changes. */
		page?: string | null;
		failed?: string | null;
		/** What was caught, for the problem line. See `Problem.failure`. */
		failure?: unknown;
		/** The cards are the last answer, kept quiet and out of reach while the next one comes. */
		held?: boolean;
		/** A control that is part of the title (an entity page's tabs), drawn just after it. */
		beside?: Snippet;
		/** Let `beside` name the section instead of the title. See `PageHeader.titleHidden`. */
		titleHidden?: boolean;
		/** What the wall is doing, after the count. See `PageHeader.status`. */
		status?: Snippet;
		/** A band above the title, for a wall embedded in a page about something. */
		above?: Snippet;
		/** The screen's own controls: a search box, an add form. */
		controls?: Snippet;
		/** A sentence under the title. See PageHeader. */
		lede?: Snippet;
		children: Snippet;
		/** The screen's pager, drawn in one place under every wall. */
		pager?: Snippet;
		/** Attached to the wall, so the screen's paging can measure a real card. */
		measure?: (element: HTMLElement) => (() => void) | void;
		/** What this wall's cards carry under their marks, so the ones on their way are as tall. */
		cardHolds?: 'line' | 'answers';
		/** A name for this wall, where a card's height is the read's answer: the first card's
		 *  height is kept under it, and the cards on their way stand as tall. See `rememberedRoom`. */
		room?: string;
		/** Floats over the wall (the selection bar), in the frame's floating slot. */
		floating?: Snippet;
		/**
		 * Drawn inside a screen with its own frame, as an Organize queue is: one frame per screen.
		 */
		inside?: boolean;
		/** The children are rows rather than cards: a phone's choice (`WallLook`). */
		rows?: boolean;
		/** The wall's paging, where a phone joins its pages into one scroll. See `CardPaging.joins`. */
		joined?: Pick<CardPaging, 'joins' | 'failed' | 'again'>;
		/** What the cards are, plural, for the line that says the next ones couldn't be read. */
		noun?: string;
		/** Room is kept at the wall's edge for the letters down it (`LetterIndex`). */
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

	/** The count for the heading's badge. */
	const counted = $derived(total ?? drawn);

	/* The size slider's chosen width; null keeps the responsive floor and stretching. */
	const chosenWidth = $derived(cardWidthForStep(gridSize.step));

	/* Placeholders to the foot of the window: a card's floor and its shape, or a phone's row. */
	const NARROWEST = 200;
	const CARD_SHAPE = 3 / 2;
	const ROW_HEIGHT = 64;
	/* How tall this wall's first card stood last time, for the ones on their way. */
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

<!-- The one page shape, from PageFrame. The wall eases in on each new answer; the pager goes
to the frame's footer, absent when the screen pages nothing. -->

{#snippet wall()}
	{#if failed}
		<Problem {failure} message={failed} />
	{:else if loading && drawn === 0}
		<!-- The cards' own boxes, on the wall's own tracks. -->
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
		<!-- The wall's own glyph, so an empty wall reads as this one's. -->
		<Empty scope="page" {icon} action={emptyAction}>{empty}</Empty>
	{:else}
		<div
			class="wall"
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
	/* auto-fill, so a lone card is not stretched to the window; min() so a column never
	overflows the wall. */

	.wall {
		/* Room for the top row's hover lift, which the scroller would clip. */
		padding-block-start: var(--space-1);
		--card-floor: 260px;
		/* Declared as well as set inline: an undefined property would drop the whole track. */
		--card-width: var(--card-floor);
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(min(var(--card-floor), 100%), 1fr));
		gap: var(--space-4);
	}

	/* A chosen notch is a floor, so the cards fill the row with no hole at its end. */
	.wall.sized {
		grid-template-columns: repeat(auto-fill, minmax(min(var(--card-width), 100%), 1fr));
	}

	/* The held answer dims after a beat, so a quick answer swaps with no dimming. */
	.wall {
		transition: opacity var(--dur-fast) var(--ease);
	}

	.wall.held {
		opacity: 0.6;
		transition: opacity var(--dur-base) var(--ease) var(--dur-fast);
	}

	/* The wall puts its own scroll right as rows join it. */
	.wall.joined {
		overflow-anchor: none;
	}

	.wall.indexed {
		padding-inline-end: var(--space-5);
	}

	/* Two columns on a phone held upright, whatever size was chosen on a desk: at three a name is cut. */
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
	/* On its side a phone is wide and short, and two columns would each stand twice its height. */
	@media (pointer: coarse) and (max-height: 500px) and (min-width: 540px) and (max-width: 1023px) {
		.wall:not(.rows),
		.wall.sized:not(.rows) {
			grid-template-columns: repeat(5, minmax(0, 1fr));
		}
	}
</style>
