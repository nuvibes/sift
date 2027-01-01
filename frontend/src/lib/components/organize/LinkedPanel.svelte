<script lang="ts">
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import type { OnPaging } from '$lib/components/common/Pager.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import PanelBar from '$lib/components/organize/PanelBar.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import type { IconName } from '$lib/design/icons';
	import { onDestroy, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { page as address, type ReadonlyURL } from '$app/state';
	import { anchorIn, asked, rememberAnchor } from '$lib/grid/anchor';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { exactly, onRecord } from '$lib/shell/when';

	type Linked = components['schemas']['LinkedEntity'];

	const PAGE = 50;

	let { onpaging }: { onpaging?: OnPaging } = $props();

	let items = $state<Linked[]>([]);
	let total = $state(0);

	const paging = new CardPaging(PAGE);
	const path = address.url.pathname;
	let arriving = true;

	const KIND = 'kind';
	const subject = $derived(kindIn(address.url));

	function kindIn(url: ReadonlyURL): string {
		const kind = url.searchParams.get(KIND) ?? '';
		return Object.hasOwn(KINDS, kind) ? kind : '';
	}
	let files = $state(0);
	let loading = $state(true);
	let failed = $state(false);
	let failure: unknown = $state(null);

	async function load() {
		failed = false;
		const kind = subject;
		try {
			const page = await paging.fill(
				kind,
				() => items,
				(query) => {
					loading = true;
					return api.get<components['schemas']['LinkedLedger']>('/stash-boxes/linked', {
						query: { subject: kind, ...asked(query) }
					});
				},
				(ledger) => ({ rows: ledger.items, total: ledger.total, offset: ledger.offset ?? 0 })
			);
			if (page === null) return;
			items = page.rows;
			total = page.total;
			if (page.answer) files = page.answer.files;
			paging.land(page.offset);
			const first = items[0];
			rememberAnchor(address.url, path, first ? key(first) : null, page.offset);
		} catch (error) {
			[failed, failure] = [true, error];
		} finally {
			loading = false;
		}
	}

	let kindAt: string | null = null;
	$effect(() => {
		void paging.offset;
		void paging.size;
		const kind = subject;
		if (arriving) {
			arriving = false;
			kindAt = kind;
			paging.arrive(untrack(() => anchorIn(address.url)));
		} else if (kind !== kindAt) {
			kindAt = kind;
			if (untrack(() => paging.restart())) return;
		}
		untrack(() => void load());
	});

	whenChanged(libraryChanges, () => void load());

	function showKind(kind: string): void {
		void goto(kind ? `${path}?${KIND}=${encodeURIComponent(kind)}` : path, {
			reset: false
		});
	}

	$effect(() => {
		onpaging?.(paging.asPager(items.length, total, 'links'));
	});
	onDestroy(() => onpaging?.(null));

	const KINDS: Record<string, { wall: string; icon: IconName; word: string }> = {
		person: { wall: 'people', icon: 'person', word: 'Person' },
		site: { wall: 'sites', icon: 'public', word: 'Site' },
		tag: { wall: 'tags', icon: 'shoppingmode', word: 'Tag' }
	};

	const kindOptions = [
		{ value: '', label: 'Everything' },
		{ value: 'person', label: 'People' },
		{ value: 'site', label: 'Sites' },
		{ value: 'tag', label: 'Tags' }
	];

	let opened = $state<Set<string>>(new Set());

	function key(one: Linked): string {
		return `${one.id}:${one.box_id}`;
	}

	function toggle(one: Linked): void {
		const next = new Set(opened);
		const id = key(one);
		if (next.has(id)) next.delete(id);
		else next.add(id);
		opened = next;
	}
</script>

<section>
	{#if failed}
		<Problem
			{failure}
			message="Sift couldn't load enriched records. Reload the page to try again."
		/>
	{:else if !loading && total === 0 && subject === ''}
		<Empty scope="page" icon="inventory_2" title="No stash-box links yet">
			Every Person, Site and Tag linked to a stash-box appears here.
		</Empty>
	{:else}
		<PanelBar>
			<p class="files">
				{#if files > 0}
					{files === 1 ? '1 file has' : `${files.toLocaleString()} files have`} details from a stash-box,
					and you can
					<a href="/browse?enriched=stash">see them in Browse</a>. Below are the People, Sites and
					Tags linked to a stash-box.
				{:else}
					People, Sites and Tags linked to a stash-box.
				{/if}
			</p>
			<Select label="Which kind" value={subject} options={kindOptions} onValueChange={showKind} />
		</PanelBar>
		{#if loading && items.length === 0}
			<PanelLoading of="rows" />
		{:else}
			<DataRows {items} key={(one: Linked) => key(one)} label="Links, newest first">
				{#snippet row(one: Linked)}
					{@const kind = KINDS[one.subject] ?? KINDS.person}
					<DataRow
						compact
						expanded={opened.has(key(one))}
						ontoggle={() => toggle(one)}
						toggleLabel="what {one.box} wrote to {one.name}"
					>
						<span class="named">
							<Tooltip label={kind.word}>
								<span class="kind" role="img" aria-label={kind.word}>
									<Icon name={kind.icon} size={16} />
								</span>
							</Tooltip>
							<a class="name" href="/{kind.wall}/{one.id}">{one.name}</a>
							{#if one.known_as && one.known_as !== one.name}
								<span class="known">as {one.known_as}</span>
							{/if}
						</span>
						{#snippet trailing()}
							<Tooltip label={exactly(one.fetched_at)}>
								<span class="data">{one.box} &middot; {onRecord(one.fetched_at)}</span>
							</Tooltip>
						{/snippet}
						{#snippet expansion()}
							{#if opened.has(key(one))}
								<p class="wrote"><HistorySentence pieces={one.said} /></p>
							{/if}
						{/snippet}
					</DataRow>
				{/snippet}
			</DataRows>
		{/if}
	{/if}
</section>

<style>
	.files {
		flex: 1 1 24ch;
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.files a {
		color: var(--sift-accent-text);
	}

	.named {
		display: inline-flex;
		align-items: center;
		min-inline-size: 0;
	}

	.kind {
		display: inline-flex;
		margin-inline-end: var(--space-2);
		color: var(--sift-ink-3);
	}

	.name {
		min-inline-size: 0;
		color: var(--sift-accent-text);
		text-decoration: none;
		overflow-wrap: anywhere;
	}

	.name:hover {
		text-decoration: underline;
	}

	.known {
		margin-inline-start: var(--space-2);
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.data {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}

	.wrote {
		margin: 0 0 var(--space-2) var(--space-5);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}
</style>
