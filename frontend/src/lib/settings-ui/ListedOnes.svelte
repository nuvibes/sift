<script lang="ts" module>
	/** One thing on the page: by its name, which opens it, and why it is listed where that is known.
	 * One with no name is a file this user may not see; one with no id has nowhere to go. */
	export interface ListedOne {
		key: string;
		id: string | null;
		name: string | null;
		why?: string | null;
	}

	/** What one read of the page answers: how many there are, and the ones read. */
	export interface ListedPage {
		total: number;
		items: ListedOne[];
	}
</script>

<script lang="ts">
	/* The things a count counts, on a page of their own: the press on the count opens it. */
	import type { Snippet } from 'svelte';
	import {
		AssetLink,
		Button,
		DataRow,
		DataRows,
		Empty,
		Problem,
		ShowMore,
		Loading,
		RowSkeleton
	} from '$lib/components/common';
	import type { ButtonTone } from '$lib/components/common';
	import { hrefOfPiece } from '$lib/components/common/history';
	import { pieceOf, thing } from '$lib/components/common/toast-pieces';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { drilldown } from './drilldown.svelte';

	interface Props {
		/** The page's title, which also names its list. */
		title: string;
		/** The page's crumb in a settings path. */
		door: string;
		kind: 'asset' | 'folder';
		load: (limit: number, offset: number) => Promise<ListedPage>;
		tone?: ButtonTone;
		children: Snippet;
	}

	let { title, door, kind, load, tone = 'link', children }: Props = $props();

	/* LIVE: nothing moves it (read each time the page opens; the count that opens it is re-read) */
	/* How many one read asks for; the page draws a few at a time of them. */
	const READ = 50;

	let items = $state<ListedOne[] | null>(null);
	let total = $state(0);
	let failed = $state(false);
	let failure: unknown = $state(null);
	const few = new FirstFew(() => total, { held: () => items?.length ?? 0, fetch: () => read() });

	async function open(): Promise<void> {
		drilldown.open(title, page, door);
		[items, total, failed] = [null, 0, false];
		few.fewer();
		await read();
	}

	async function read(): Promise<void> {
		const held = items ?? [];
		try {
			const answer = await load(READ, held.length);
			/* What left the list between two reads shifts the rest: a row already held is not drawn
			   twice, and a read that finds no more is the end of the list. */
			const known = new Set(held.map((one) => one.key));
			items = [...held, ...answer.items.filter((one) => !known.has(one.key))];
			total = answer.items.length > 0 ? answer.total : items.length;
		} catch (error) {
			[failed, failure] = [true, error];
		}
	}
</script>

<Button {tone} onclick={() => void open()}>{@render children()}</Button>

{#snippet page()}
	{#if failed}
		<Problem {failure} message="Couldn't load the list. Go back and open the list again." />
	{:else if items === null}
		<Loading><RowSkeleton edges ends={['press']} /></Loading>
	{:else if items.length === 0}
		<Empty scope="block">Nothing is left on this list.</Empty>
	{:else}
		<DataRows items={few.of(items)} key={(one: ListedOne) => one.key} label={title} edges>
			{#snippet row(one: ListedOne)}
				<DataRow>
					<span class="subject">
						{#if one.name === null}
							A file
						{:else if one.id === null}
							{one.name}
						{:else if kind === 'asset'}
							{@const id = one.id}
							<AssetLink {id}>{one.name}</AssetLink>
						{:else}
							<a
								class="folder word-link"
								href={hrefOfPiece(pieceOf(thing(kind, one.id, one.name)))}
							>
								{one.name}
							</a>
						{/if}
						{#if one.why}<span class="why">{one.why}</span>{/if}
					</span>
				</DataRow>
			{/snippet}
		</DataRows>
		<ShowMore of={few} />
	{/if}
{/snippet}

<style>
	/* The name, and why under it, one step down. */
	.subject {
		display: flex;
		flex-direction: column;
		align-items: flex-start;
		gap: var(--space-1);
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	.folder {
		color: var(--sift-accent-text);
		text-decoration: none;
	}

	.folder:hover,
	.folder:focus-visible {
		text-decoration: underline;
	}

	.why {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}
</style>
