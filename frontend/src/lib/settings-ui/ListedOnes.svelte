<script lang="ts" module>
	export interface ListedOne {
		key: string;
		id: string | null;
		name: string | null;
		why?: string | null;
	}

	export interface ListedPage {
		total: number;
		items: ListedOne[];
	}
</script>

<script lang="ts">
	import type { Snippet } from 'svelte';
	import AssetLink from '$lib/components/common/AssetLink.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import type { ButtonTone } from '$lib/components/common/Button.svelte';
	import { hrefOfPiece } from '$lib/components/common/history';
	import { pieceOf, thing } from '$lib/components/common/toast-pieces';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import { drilldown } from './drilldown.svelte';

	interface Props {
		title: string;
		door: string;
		kind: 'asset' | 'folder';
		load: (limit: number, offset: number) => Promise<ListedPage>;
		tone?: ButtonTone;
		children: Snippet;
	}

	let { title, door, kind, load, tone = 'link', children }: Props = $props();

	/* LIVE: nothing moves it (read each time the page opens; the count that opens it is re-read) */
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
		<Problem {failure} message="Sift couldn't load the list. Go back and open the list again." />
	{:else if items === null}
		<Loading><RowSkeleton edges ends={['press']} /></Loading>
	{:else if items.length === 0}
		<Empty scope="block">This list is empty.</Empty>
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
