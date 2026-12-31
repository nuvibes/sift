<script lang="ts">
	/* The groups of look-alike faces waiting for a name. The groups under five faces and the
	 * discarded ones are left out behind two chips at the tab line's end, each a filter of this one
	 * wall read off the address; the page is kept there too (`from`), placed by the server. */
	import { page as address } from '$app/state';
	import { onDestroy, untrack } from 'svelte';

	import FaceGroups from '$lib/components/faces/FaceGroups.svelte';
	import { Empty, Problem } from '$lib/components/common';
	import PanelLoading from '$lib/components/organize/PanelLoading.svelte';
	import type { OnPaging } from '$lib/components/common/Pager.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import type { OnTools } from '$lib/components/organize/OrganizeHeader.svelte';
	import { answered } from '$lib/organize/organize.svelte';
	import { anchorIn, rememberAnchor } from '$lib/grid/anchor';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import {
		TO_CHECK_PER_PAGE as PAGE,
		toCheck,
		type FaceGroup,
		type ToCheckShow
	} from '$lib/people/faces.svelte';

	/** Where the pager and the two chips go, both drawn by the route. */
	let { onpaging, ontools }: { onpaging?: OnPaging; ontools?: OnTools } = $props();

	const WALL = '/organize/faces-to-name';

	const show = $derived(address.url.searchParams.get('show'));
	const aside = $derived(show === 'discarded');
	const small = $derived(show === 'small');
	const showing = $derived<ToCheckShow>(aside ? 'ignored' : small ? 'small' : 'waiting');

	let groups = $state<FaceGroup[]>([]);
	let total = $state(0);
	/* How many groups each chip opens, off the last answer; null before the first one. */
	let underFloor = $state<number | null>(null);
	let discarded = $state<number | null>(null);
	const someSmall = $derived((underFloor ?? 0) > 0);
	const someDiscarded = $derived((discarded ?? 0) > 0);
	let loading = $state(true);
	let failed = $state(false);
	/** Files a running scan still has to look at: groups are piled as it runs, not before. */
	let scanning = $state(0);

	async function stillScanning(): Promise<number> {
		try {
			const left = await api.get<components['schemas']['WorkLeft']>('/faces/work-left');
			return left.files;
		} catch {
			return 0;
		}
	}
	const paging = new CardPaging(PAGE, 'faces.unnamed');

	/* The groups on screen are of another list or page than the one asked for: taken down until the
	 * answer, or they would stand under its name. */
	const turning = $derived(paging.turning(showing));
	const drawn = $derived(turning ? [] : groups);

	async function load() {
		failed = false;
		try {
			await read();
		} catch {
			failed = true;
			loading = false;
		}
	}

	async function read() {
		const asked = showing;
		/* Taken as the read starts; the address may have moved on by the answer. */
		const path = address.url.pathname;
		const page = await paging.fill(
			asked,
			() => groups,
			(query) => {
				loading = true;
				return toCheck(query, asked, aside ? undefined : 'group');
			},
			(answer) => ({
				rows: answer.items.map((one): FaceGroup => ({
					id: one.id,
					status: one.status ?? (aside ? 'ignored' : 'open'),
					size: one.size,
					faces: one.faces
				})),
				total: answer.total,
				offset: answer.offset
			})
		);
		// Overtaken by a newer read, which finishes this one's work.
		if (page === null) return;
		groups = page.rows;
		total = page.total;
		// A landing brings no answer, so the count on screen stands.
		if (page.answer) {
			underFloor = page.answer.small_groups;
			discarded = page.answer.discarded_groups;
		}
		/* In the same synchronous turn as the rows (`CardPaging.land`). */
		paging.land(page.offset);
		rememberAnchor(address.url, path, groups[0]?.id, page.offset);
		loading = false;
		scanning = 0;
		if (groups.length === 0 && asked === 'waiting') {
			void stillScanning().then((files) => {
				if (asked === showing) scanning = files;
			});
		}
	}

	/*
	 * Arrive on the address's anchor whenever the filter is entered; an offset cannot cross
	 * filters.
	 */
	let arrivedFor: ToCheckShow | null = null;
	$effect(() => {
		const now = showing;
		if (now !== arrivedFor) {
			arrivedFor = now;
			// Untracked: its answer writes the address; arrived before the offset is read.
			untrack(() => paging.arrive(anchorIn(address.url)));
		}
		void paging.offset;
		void paging.size;
		void answered.stamp;
		/* Untracked, as on every wall, or `land` would re-run it. */
		untrack(() => void load());
	});

	reloadOnLibraryChange(() => load());

	$effect(() => {
		/* Another page of this list has the same total; another list's is not known yet. */
		const unknown = turning === 'list' || (loading && groups.length === 0);
		onpaging?.({
			...paging.asPager(
				unknown ? 0 : groups.length,
				unknown ? 0 : total,
				/* Nouns, as `PagerProps.noun` asks: without one an empty list reads "No to name". */
				aside ? 'discarded groups' : small ? 'small groups' : 'unnamed groups'
			),
			loading: unknown
		});
	});
	onDestroy(() => onpaging?.(null));

	/* The chips, reported to the tab line, and taken back as the panel goes. */
	$effect(() => {
		ontools?.(small || aside || someSmall || someDiscarded ? heldBack : null);
	});
	onDestroy(() => ontools?.(null));

	const scanLine = $derived(
		`Sift is still looking for faces in ${scanning.toLocaleString()} ${scanning === 1 ? 'file' : 'files'}.`
	);

	/** A chip's words: the number, once it is known, and what they are. */
	const counted = (many: number | null, kind: 'small' | 'discarded') =>
		many === null
			? `${kind === 'small' ? 'Small' : 'Discarded'} groups`
			: `${many.toLocaleString()} ${kind} ${many === 1 ? 'group' : 'groups'}`;
</script>

<!-- Links, so the filter survives a refresh and a shared link; the lit one leads back to them all. -->
{#snippet heldBack()}
	{#if small || someSmall}{@render chip(counted(underFloor, 'small'), 'small', small)}{/if}
	{#if aside || someDiscarded}
		{@render chip(counted(discarded, 'discarded'), 'discarded', aside)}
	{/if}
{/snippet}

{#snippet chip(words: string, opens: string, lit: boolean)}
	<Chip
		shape="square"
		tone={lit ? 'accent' : 'quiet'}
		selected={lit}
		href={lit ? WALL : `${WALL}?show=${opens}`}
	>
		{words}
	</Chip>
{/snippet}

<section class="panel">
	{#if failed && drawn.length === 0}
		<Problem message="The groups couldn't be loaded. Reload the page to try again." />
	{:else if turning || (loading && groups.length === 0)}
		<PanelLoading of="cards" />
	{/if}
	{#if groups.length === 0 && !loading && !failed && !turning}
		<Empty
			scope="page"
			icon="group"
			title={aside ? 'Nothing discarded' : small ? 'No small groups' : 'No unnamed faces'}
		>
			{#if aside}
				A group you discard stays listed here, and you can restore the group at any time.
			{:else if small}
				Groups of fewer than five faces are kept here, so the main list shows the people who appear
				most.
			{:else if scanning > 0}
				{scanLine} Groups appear here as the scan goes on.
			{:else}
				Faces Sift doesn't recognize appear here in groups, so you name a person once rather than
				hundreds of times.
			{/if}
		</Empty>
	{:else if groups.length > 0}
		{#if aside}
			<p class="said">
				Sift doesn't ask about the groups you discarded. You can restore one at any time.
			</p>
		{/if}
		<!-- Kept through a turn, so what it reads once is not read again for every page. -->
		<FaceGroups
			status={aside ? 'ignored' : 'open'}
			supplied={drawn}
			onreload={load}
			measure={paging.cards}
			quiet
		/>
	{/if}
</section>

<style>
	.panel {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.said {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}
</style>
