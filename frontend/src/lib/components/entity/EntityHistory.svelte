<script lang="ts">
	/*
	 * One thing's history, as a panel inside a tab: the asking, the two empty states and the Undo,
	 * around `HistoryList`. Read once per showing; an answer for a subject left behind is dropped.
	 * NOT ON THE GALLERY: it fetches on mount, so an entry would draw whatever the running library
	 * held; HistoryList, HistoryRow, Empty and Problem are there.
	 */
	import type { Snippet } from 'svelte';
	import { Empty, HistoryList, Problem } from '$lib/components/common';
	import {
		historyOfCollection,
		historyOfPerson,
		historyOfPhotoSet,
		historyOfSite,
		historyOfSong,
		historyOfTag,
		pressFilesOn,
		undoHistoryEvent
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
	}

	let { subject, id, name, waiting }: Props = $props();

	/** How each kind's thread is read. */
	const READS: Record<Props['subject'], (id: string) => Promise<HistoryEvent[]>> = {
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
		if (on === 'person' || on === 'tag') return undefined;
		return async (eventId: string, offset: number) =>
			(await pressFilesOn(on, id, eventId, offset)).items;
	});

	/* null is not asked yet; an empty list is asked with nothing recorded. */
	let events = $state<HistoryEvent[] | null>(null);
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
			const what = await READS[subject](id);
			if (whose(subject, id) === wanted) {
				events = what;
				failed = false;
			}
		} catch (error) {
			// Only a failure for the subject on screen is shown.
			if (whose(subject, id) === wanted) [failed, failure] = [true, error];
		}
	}

	// Once per subject.
	$effect(() => {
		if (id) void read();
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
			await read();
		} catch (error) {
			// The server's own sentence where it wrote one, as for a name another thing holds now.
			const said = error instanceof ApiError && error.said ? error.message : null;
			toasts.show(said ?? "That change couldn't be undone", { tone: 'error' });
		} finally {
			undoing = null;
		}
	}
</script>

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
				emptyText={name ? `Nothing has been recorded about ${name} yet.` : undefined}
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
