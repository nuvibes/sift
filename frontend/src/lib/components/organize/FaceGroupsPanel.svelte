<script lang="ts">
	import { page as address } from '$app/state';
	import { onDestroy, untrack } from 'svelte';

	import FaceGroups from '$lib/components/faces/FaceGroups.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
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

	let { onpaging, ontools }: { onpaging?: OnPaging; ontools?: OnTools } = $props();

	const WALL = '/organize/faces-to-name';

	const show = $derived(address.url.searchParams.get('show'));
	const aside = $derived(show === 'discarded');
	const small = $derived(show === 'small');
	const showing = $derived<ToCheckShow>(aside ? 'ignored' : small ? 'small' : 'waiting');

	let groups = $state<FaceGroup[]>([]);
	let total = $state(0);
	let underFloor = $state<number | null>(null);
	let discarded = $state<number | null>(null);
	const someSmall = $derived((underFloor ?? 0) > 0);
	const someDiscarded = $derived((discarded ?? 0) > 0);
	let loading = $state(true);
	let failed = $state(false);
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
		if (page === null) return;
		groups = page.rows;
		total = page.total;
		if (page.answer) {
			underFloor = page.answer.small_groups;
			discarded = page.answer.discarded_groups;
		}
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

	let arrivedFor: ToCheckShow | null = null;
	$effect(() => {
		const now = showing;
		if (now !== arrivedFor) {
			arrivedFor = now;
			untrack(() => paging.arrive(anchorIn(address.url)));
		}
		void paging.offset;
		void paging.size;
		void answered.stamp;
		untrack(() => void load());
	});

	reloadOnLibraryChange(() => load());

	$effect(() => {
		const unknown = turning === 'list' || (loading && groups.length === 0);
		onpaging?.({
			...paging.asPager(
				unknown ? 0 : groups.length,
				unknown ? 0 : total,
				aside ? 'discarded groups' : small ? 'small groups' : 'unnamed groups'
			),
			loading: unknown
		});
	});
	onDestroy(() => onpaging?.(null));

	$effect(() => {
		ontools?.(small || aside || someSmall || someDiscarded ? heldBack : null);
	});
	onDestroy(() => ontools?.(null));

	const scanLine = $derived(
		`Sift is still scanning ${scanning.toLocaleString()} ${scanning === 1 ? 'file' : 'files'} for faces.`
	);

	const counted = (many: number | null, kind: 'small' | 'discarded') =>
		many === null
			? `${kind === 'small' ? 'Small' : 'Discarded'} groups`
			: `${many.toLocaleString()} ${kind} ${many === 1 ? 'group' : 'groups'}`;
</script>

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
		<Problem message="Sift couldn't load the groups. Reload the page to try again." />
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
				You can restore groups you discard here.
			{:else if small}
				Groups with fewer than five faces are here, so the main list shows the People who appear
				most.
			{:else if scanning > 0}
				{scanLine} Groups appear here during the scan.
			{:else}
				Faces Sift doesn't recognize appear here in groups, so you only need to name each Person
				once.
			{/if}
		</Empty>
	{:else if groups.length > 0}
		{#if aside}
			<p class="said">
				Sift doesn't ask about groups you discarded. You can restore them at any time.
			</p>
		{/if}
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
