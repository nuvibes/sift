<script lang="ts">
	/* NOT ON THE GALLERY: it fetches on mount, so an entry would draw whatever the running library held; HistoryList, HistoryRow, Empty and Problem are there. */
	import { untrack, type Snippet } from 'svelte';
	import HistoryList from '$lib/components/common/HistoryList.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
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
		undoAt,
		type HistoryAsk,
		type HistoryPage
	} from '$lib/api/history';
	import { ApiError } from '$lib/api/client';
	import type { HistoryEvent } from '$lib/components/common/history';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { rereadOnHistoryChange } from '$lib/library/changes.svelte';

	interface Props {
		subject: 'person' | 'site' | 'tag' | 'collection' | 'photo_set' | 'song';
		id: string;
		name?: string;
		waiting?: Snippet;
		crumbs?: Crumb[];
		identity?: Snippet;
		tabs?: Snippet;
	}

	let { subject, id, name, waiting, crumbs, identity, tabs }: Props = $props();

	const READS: Record<Props['subject'], (id: string, ask: HistoryAsk) => Promise<HistoryPage>> = {
		person: historyOfPerson,
		site: historyOfSite,
		tag: historyOfTag,
		collection: historyOfCollection,
		photo_set: historyOfPhotoSet,
		song: historyOfSong
	};

	const pressFiles = $derived.by(() => {
		const on = subject;
		if (on === 'tag') return undefined;
		return async (eventId: string, offset: number) =>
			(await pressFilesOn(on, id, eventId, offset)).items;
	});

	const PAGE = 50;

	let events = $state<HistoryEvent[] | null>(null);
	let total = $state(0);
	let offset = $state(0);
	let term = $state('');
	let words = $state('');
	let failed = $state(false);
	let failure: unknown = $state(null);
	let undoing = $state<string | null>(null);

	function whose(subject: Props['subject'], id: string): string {
		return `${subject}:${id}`;
	}

	async function read(quietly = false) {
		const wanted = whose(subject, id);
		if (!quietly) {
			events = null;
			failed = false;
		}
		try {
			const what = await READS[subject](id, { offset, limit: PAGE, q: words || undefined });
			if (whose(subject, id) === wanted) {
				events = what.items.toReversed();
				total = what.total;
				failed = false;
				if (events.length === 0 && total > 0) void turnTo(Math.floor((total - 1) / PAGE) * PAGE);
			}
		} catch (error) {
			if (whose(subject, id) === wanted) [failed, failure] = [true, error];
		}
	}

	async function turnTo(to: number) {
		offset = Math.max(0, to);
		await read(true);
	}

	function search(typed: string) {
		if (typed === words) return;
		words = typed;
		offset = 0;
		void read(true);
	}

	$effect(() => {
		if (id && subject)
			untrack(() => {
				offset = 0;
				term = words = '';
				void read();
			});
	});

	rereadOnHistoryChange(() => {
		if (id) void read(true);
	});

	async function undoEvent(event: HistoryEvent) {
		const door = event.undo;
		if (!door || undoing) return;
		undoing = door.id;
		try {
			toasts.show(await undoAt(door, event));
			await read(true);
		} catch (error) {
			const said = error instanceof ApiError && error.said ? error.message : null;
			toasts.show(said ?? "Sift couldn't undo that change", { tone: 'error', failure: error });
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
					<Problem {failure} message="Sift couldn't load that history." />
				{:else if events === null}
					<Loading label={`Loading history${name ? ` for ${name}` : ''}`}>
						<RowSkeleton lead="mark" />
					</Loading>
				{:else}
					<HistoryList
						{events}
						{undoing}
						onundo={(event) => void undoEvent(event)}
						own={{ kind: subject, id }}
						emptyText={words
							? `No matches for "${words}".`
							: name
								? `No history for ${name} yet.`
								: undefined}
						{pressFiles}
					/>
				{/if}
			</div>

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
	.entity-history {
		display: grid;
		grid-template-columns: repeat(auto-fit, minmax(min(100%, calc(var(--page-measure) / 2)), 1fr));
		gap: var(--space-5);
		align-items: start;
	}

	.thread,
	.beside {
		min-inline-size: 0;
		max-inline-size: var(--page-measure);
	}
</style>
