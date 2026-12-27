<script lang="ts">
	/*
	 * One thing's History tab, in the frame every screen uses: the identity and the tab strip in
	 * the header, a search of the whole thread on the tab line, the thread newest first a page at
	 * a time, and the app's pager in the foot, as App History has. A search and a turn of the page
	 * are asked of the server; an answer for a subject left behind is dropped.
	 * NOT ON THE GALLERY: it fetches on mount, so an entry would draw whatever the running library
	 * held; HistoryList, HistoryRow, Empty and Problem are there.
	 */
	import { untrack, type Snippet } from 'svelte';
	import { Empty, HistoryList, Problem, type Crumb } from '$lib/components/common';
	import Pager from '$lib/components/common/Pager.svelte';
	import PageAbove from '$lib/components/shell/PageAbove.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import WallControls from './WallControls.svelte';
	import {
		historyOfCollection,
		historyOfPerson,
		historyOfPhotoSet,
		historyOfSite,
		historyOfSong,
		historyOfTag,
		pressFilesOn,
		undoHistoryEvent,
		type HistoryAsk,
		type HistoryPage
	} from '$lib/api/history';
	import { ApiError } from '$lib/api/client';
	import type { HistoryEvent } from '$lib/components/common/history';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { rereadOnHistoryChange } from '$lib/library/changes.svelte';

	interface Props {
		/** What kind of thing this is the history of; decides the address and the words. */
		subject: 'person' | 'site' | 'tag' | 'collection' | 'photo_set' | 'song';
		id: string;
		/** What the thing is called, for the words around its thread. */
		name?: string;
		/** What is waiting on this thing, in a column beside the thread (under it when narrow). */
		waiting?: Snippet;
		/** The way here, for the frame. */
		crumbs?: Crumb[];
		/** Who or what this is, above the tab row, as every other tab of the page draws it. */
		identity?: Snippet;
		/** The page's tab strip, which is this tab's heading row. */
		tabs?: Snippet;
	}

	let { subject, id, name, waiting, crumbs, identity, tabs }: Props = $props();

	/** How each kind's thread is read. */
	const READS: Record<Props['subject'], (id: string, ask: HistoryAsk) => Promise<HistoryPage>> = {
		person: historyOfPerson,
		site: historyOfSite,
		tag: historyOfTag,
		collection: historyOfCollection,
		photo_set: historyOfPhotoSet,
		song: historyOfSong
	};

	/* The pages whose lines page their files: what was added, taken off or downloaded from them. */
	const pressFiles = $derived.by(() => {
		const on = subject;
		if (on === 'tag') return undefined;
		return async (eventId: string, offset: number) =>
			(await pressFilesOn(on, id, eventId, offset)).items;
	});

	/** A page of lines, the same as App History's. */
	const PAGE = 50;

	/* null is not asked yet; an empty list is asked with nothing recorded. One page, newest first,
	   of `total` lines in all, or of those the search found. */
	let events = $state<HistoryEvent[] | null>(null);
	let total = $state(0);
	let offset = $state(0);
	/** What is typed in the box, and what was last asked of the server. */
	let term = $state('');
	let words = $state('');
	let failed = $state(false);
	let failure: unknown = $state(null);
	/** The event whose undo is in flight, so only its row spins. */
	let undoing = $state<string | null>(null);

	/** Which thing an answer belongs to. Compared after the await, never before the ask. */
	function whose(subject: Props['subject'], id: string): string {
		return `${subject}:${id}`;
	}

	/** `quietly` keeps the thread up during a re-read after a decision. */
	async function read(quietly = false) {
		const wanted = whose(subject, id);
		// Cleared before asking, or the last subject's events sit under this one's name.
		if (!quietly) {
			events = null;
			failed = false;
		}
		try {
			const what = await READS[subject](id, { offset, limit: PAGE, q: words || undefined });
			if (whose(subject, id) === wanted) {
				// The server keeps a thread oldest first; a paged list reads from its newest.
				events = what.items.toReversed();
				total = what.total;
				failed = false;
				// The page asked for has emptied (an undo, a narrower search): the last one that holds any.
				if (events.length === 0 && total > 0) void turnTo(Math.floor((total - 1) / PAGE) * PAGE);
			}
		} catch (error) {
			// Only a failure for the subject on screen is shown.
			if (whose(subject, id) === wanted) [failed, failure] = [true, error];
		}
	}

	/** Another page of the same thread, the one on screen staying up until it lands. */
	async function turnTo(to: number) {
		offset = Math.max(0, to);
		await read(true);
	}

	/** A search of the whole thread, from its first page. */
	function search(typed: string) {
		if (typed === words) return;
		words = typed;
		offset = 0;
		void read(true);
	}

	// Once per subject: what the read itself looks at (the lines held) must not ask again.
	$effect(() => {
		if (id && subject)
			untrack(() => {
				offset = 0;
				term = words = '';
				void read();
			});
	});

	/* Read again quietly whenever a write may have moved what it records, here or elsewhere. */
	rereadOnHistoryChange(() => {
		if (id) void read(true);
	});

	/*
	 * Take one event back through whichever door recorded it; a row with no door draws no button.
	 */
	async function undoEvent(event: HistoryEvent) {
		const door = event.undo;
		if (!door || undoing) return;
		undoing = door.id;
		try {
			// Part of it could not come back (a file deleted since): said, not left to be noticed.
			const short = await undoHistoryEvent(event);
			if (short) toasts.show(short);
			await read(true);
		} catch (error) {
			// The server's own sentence where it wrote one, as for a name another thing holds now.
			const said = error instanceof ApiError && error.said ? error.message : null;
			toasts.show(said ?? "That change couldn't be undone", { tone: 'error', failure: error });
		} finally {
			undoing = null;
		}
	}
</script>

<PageFrame {crumbs}>
	{#snippet header()}
		{#if identity}<PageAbove>{@render identity()}</PageAbove>{/if}
		<PageHeader title="History" icon="history" level={2} titleHidden beside={tabs}>
			{#snippet controls()}
				<WallControls noun="line" plural="history" bind:term onsettled={search} />
			{/snippet}
		</PageHeader>
	{/snippet}
	{#snippet children()}
		<div class="entity-history">
			<div class="thread">
				{#if failed}
					<Problem {failure} message="That history couldn't be read." />
				{:else if events === null}
					<Empty scope="block" busy>Reading what happened{name ? ` to ${name}` : ''}</Empty>
				{:else}
					<HistoryList
						{events}
						{undoing}
						onundo={(event) => void undoEvent(event)}
						own={{ kind: subject, id }}
						emptyText={words
							? `Nothing in this history says "${words}".`
							: name
								? `Nothing has been recorded about ${name} yet.`
								: undefined}
						{pressFiles}
					/>
				{/if}
			</div>
			<!--
			What is waiting, in its own column outside the three states: a failed read hides nothing.
			-->

			{#if waiting}
				<div class="beside">{@render waiting()}</div>
			{/if}
		</div>
	{/snippet}
	{#snippet footer()}
		{#if events !== null && total > PAGE}
			<Pager
				{offset}
				shown={events.length}
				{total}
				noun="lines"
				perPage={PAGE}
				onfirst={() => void turnTo(0)}
				onprevious={() => void turnTo(offset - PAGE)}
				onnext={() => void turnTo(offset + PAGE)}
				onlast={() => void turnTo(Math.floor((total - 1) / PAGE) * PAGE)}
				onjump={(position) => void turnTo(Math.floor((position - 1) / PAGE) * PAGE)}
			/>
		{/if}
	{/snippet}
</PageFrame>

<style>
	/* Two columns folding to one below about 1,000px: auto-fit with half the measure as the
	   minimum, and min(100%, ...) for a phone. */
	.entity-history {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(min(100%, calc(var(--page-measure) / 2)), 1fr));
		gap: var(--space-5);
		/* Each column as tall as its own content. */
		align-items: start;
	}

	/*
	 * The measure on the columns, since 1fr has no maximum; min 0 so a long line cannot widen it.
	 */
	.thread,
	.beside {
		min-inline-size: 0;
		max-inline-size: var(--page-measure);
	}
</style>
