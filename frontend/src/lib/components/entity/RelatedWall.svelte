<script lang="ts">
	/* NOT ON THE GALLERY: it fetches on mount, so an entry for it would draw whatever the live library held; EntityGrid, EntityCard and Tabs are there. */
	import EntityCard from '$lib/components/entity/EntityCard.svelte';
	import EntityGrid from '$lib/components/entity/EntityGrid.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { screenBar, type Narrowing } from '$lib/components/shell/screen-bar.svelte';
	import { wallHeld } from '$lib/components/entity/TabLayer.svelte';
	import { untrack, type Snippet } from 'svelte';
	import type { IconName } from '$lib/design/icons';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import {
		kindOf,
		loadRelated,
		narrowingFor,
		nounFor,
		ordersFor,
		pinnableOf,
		relatedHref,
		RELATED_PER_PAGE,
		NAME_WORDS,
		TabWords,
		tabSort,
		type EntityKind,
		type RelatedKind,
		type RelatedRow
	} from '$lib/entity/related.svelte';
	import EntityWallFlows from '$lib/components/entity/EntityWallFlows.svelte';
	import { WallVerbs } from '$lib/components/entity/wall-verbs.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
	import { menuVerbs } from '$lib/components/common/verbs';
	import { entityVerbs } from '$lib/components/entity/verbs';
	import EntitySelectionBar from '$lib/components/entity/EntitySelectionBar.svelte';
	import { enrichBoxes, loadEnrichBoxes } from '$lib/entity/enrichment.svelte';
	import { personRow } from '$lib/people/person-row';
	import { siteRow } from '$lib/entity/site-row';
	import { session } from '$lib/shell/session.svelte';
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import { LOOP_SOURCE } from '$lib/grid/grid.svelte';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import { isPicked, pickFieldOf, picksOf, togglePick } from '$lib/components/entity/picks';
	import { filesSaid, picturesSaid, sizeOf, withSize } from '$lib/entity/entity-counts';
	import { fieldOf } from '$lib/components/shell/facet-labels';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { glyphOf } from '$lib/entity/entity-picture';
	import SongArtists from '$lib/components/entity/SongArtists.svelte';
	import ArtistRenameDialog from '$lib/components/entity/ArtistRenameDialog.svelte';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { emptyWallSays } from '$lib/components/shell/wall-words';

	interface Props {
		on: EntityKind;
		id: string;
		named?: string;
		showing: Exclude<RelatedKind, 'files'>;
		title: string;
		icon: IconName;
		beside?: Snippet;
		titleHidden?: boolean;
		above?: Snippet;
		crumbs?: Crumb[];
		oncount?: (total: number, searched: boolean) => void;
		under?: Snippet<[RelatedRow, Exclude<RelatedKind, 'files'>]>;
		after?: Snippet;
		trailing?: number;
	}

	let {
		on,
		id,
		named,
		showing,
		title,
		icon,
		beside,
		titleHidden = false,
		above,
		crumbs,
		oncount,
		under,
		after,
		trailing = 0
	}: Props = $props();

	let rows = $state<RelatedRow[]>([]);
	let total = $state(0);
	let loading = $state(true);
	let failed = $state<string | null>(null);
	let failure: unknown = $state(null);

	let rowsOf = $state<Exclude<RelatedKind, 'files'>>(untrack(() => showing));
	let rowsAt = $state(0);

	let entrance = $state(0);

	const held = $derived(loading && rows.length > 0);

	let answeredEmpty = $state<string | null>(null);
	const heldEmpty = $derived(loading && rows.length === 0 && answeredEmpty !== null);
	const settled = $derived(rowsOf === showing);

	const paging = $derived(new CardPaging(RELATED_PER_PAGE, `related.${showing}`));

	const tabWords = new TabWords(NAME_WORDS);
	const words = $derived(tabWords.asked);

	const order = $derived(tabSort(showing));
	const sort = $derived(order.value);

	let picked = $state(new URLSearchParams());
	let pickedFor = untrack(() => `${on}/${id}/${showing}`);
	$effect.pre(() => {
		const tab = `${on}/${id}/${showing}`;
		untrack(() => {
			if (tab === pickedFor) return;
			pickedFor = tab;
			picked = new URLSearchParams();
		});
	});
	const tabFilter: Narrowing = {
		read: () => new URLSearchParams(picked),
		write: (next) => (picked = new URLSearchParams(next)),
		within: () => {
			const held = narrowingFor(on, id, showing);
			if (words) {
				held.set('prefix', words);
				held.set('anywhere', 'true');
			}
			return held;
		}
	};

	function here() {
		return { on, id, showing, words, sort, narrowed: picked.toString() };
	}
	type Where = ReturnType<typeof here>;

	function keyOf(where: Where): string {
		return `${where.on}/${where.id}/${where.showing}\n${where.sort}\n${where.words}\n${where.narrowed}`;
	}

	const rowNoun = $derived(nounFor(showing));
	const heldNoun = $derived(nounFor(rowsOf));

	let askedFor = -1;
	let askedSize = -1;
	let askedWhere = '';

	let resetFor = '';

	let generation = 0;

	async function read(where: Where, { quiet = false } = {}) {
		const wanted = ++generation;
		if (!quiet) loading = true;
		failed = null;
		try {
			const page = await paging.fill(
				keyOf(where),
				() => rows,
				async (ask) => {
					const offset = 'offset' in ask ? ask.offset : 0;
					const got = await loadRelated(where.on, where.id, where.showing, {
						limit: ask.limit,
						offset,
						words: where.words,
						sort: where.sort,
						narrowed: where.narrowed
					});
					return { ...got, offset };
				},
				(answer) => ({ rows: answer.items, total: answer.total, offset: answer.offset })
			);
			if (page === null || wanted !== generation) return;
			if (rows.length === 0) entrance += 1;
			rows = page.rows;
			total = page.total;
			rowsOf = where.showing;
			rowsAt = page.offset;
			answeredEmpty = page.rows.length === 0 ? emptyWords : null;
			oncount?.(page.total, Boolean(where.words));
		} catch (error) {
			if (wanted !== generation) return;
			if (!quiet) {
				[failed, failure] = ["Sift couldn't load this list.", error];
				rows = [];
				total = 0;
				answeredEmpty = null;
			}
		} finally {
			if (wanted === generation) loading = false;
		}
	}

	$effect.pre(() => {
		const where = keyOf(here());
		untrack(() => {
			if (where === resetFor) return;
			resetFor = where;
			paging.offset = 0;
			loading = true;
			if (showing === 'loops' || rowsOf === 'loops') {
				rows = [];
				total = 0;
			}
		});
	});

	$effect(() => {
		const wanted = paging.offset;
		const size = paging.size;
		const where = here();
		const key = keyOf(where);
		untrack(() => {
			if (askedWhere === key && askedFor === wanted && askedSize === size) return;
			const resized = askedWhere === key && askedFor === wanted;
			askedWhere = key;
			askedFor = wanted;
			askedSize = size;
			void read(where, { quiet: resized });
		});
	});

	reloadOnLibraryChange(() => read(here(), { quiet: true }));

	const onLastPage = $derived(
		!(loading && rows.length === 0) && settled && rowsAt + rows.length >= total
	);
	const trailingHere = $derived(after && onLastPage ? trailing : 0);

	const mine = Symbol('related-wall');
	const leaving = wallHeld();

	$effect(() => {
		if (showing === 'loops') {
			screenBar.release(mine);
			return;
		}
		if (leaving()) return;
		const chosen = order;
		const kind = kindOf(showing);
		screenBar.publish(mine, {
			filterable: true,
			subject: kind ?? undefined,
			count: settled ? total : undefined,
			narrowing: tabFilter,
			fixed: showing === 'sites_within' || showing === 'tags_within' ? ['parent'] : undefined,
			resizable: true,
			playable: "These cards don't play. Open one to play its files",
			sorts: ordersFor(showing),
			sort,
			onSort: (next) => chosen.set(next)
		});
	});

	$effect(() => () => screenBar.release(mine));

	function hrefFor(row: RelatedRow): string {
		return nothingHere(row)
			? relatedHref(on, rowsOf, row.id)
			: relatedHref(on, rowsOf, row.id, named);
	}

	function nothingHere(row: RelatedRow): boolean {
		return (row.item_count ?? row.asset_count) === 0;
	}

	function detailFor(row: RelatedRow): string {
		const count = row.item_count ?? row.asset_count ?? 0;
		const counted = rowsOf === 'photo_sets' ? picturesSaid(count) : filesSaid(count);
		const said = on === 'site' && rowsOf === 'people' ? `${counted} from this Site` : counted;
		return withSize(said, count, sizeOf(row));
	}

	const emptyWords = $derived(
		emptyWallSays(
			rowNoun.many,
			words,
			false,
			showing === 'people'
				? 'Nobody else is in these files.'
				: showing === 'sites_within'
					? 'No other Sites belong to this one.'
					: showing === 'tags_within'
						? 'No Tags belong to this one yet.'
						: `No ${rowNoun.many} here yet.`
		)
	);

	const selection = new Selection();
	const gesture = new TileGesture(selection, () => rows.map((row) => row.id));
	const pinnable = $derived(pinnableOf(showing));

	function targetIds(id: string): string[] {
		return selection.has(id) ? selection.ordered(rows.map((row) => row.id)) : [id];
	}

	const wallKind = $derived(kindOf(showing));
	const verbs = new WallVerbs({
		kind: () => wallKind ?? 'person',
		rows: () =>
			rows.map((row) => ({
				id: row.id,
				name: row.name,
				favorite: row.favorite ?? false,
				hidden: hiddenOf(row),
				rating: row.rating ?? null,
				pinned: row.pinned ?? false,
				picture: pictureOf(row)
			})),
		changed: () => void read(here(), { quiet: true }),
		clear: () => selection.clear(),
		get pins() {
			return pinnable !== null && wallKind !== null;
		}
	});

	function hiddenOf(row: RelatedRow): boolean {
		return row.vault ?? row.hidden ?? false;
	}

	function pictureOf(row: RelatedRow) {
		if (wallKind === 'person') return personRow(row).picture;
		if (wallKind === 'site') return siteRow(row).picture;
		return undefined;
	}

	function enrichState(ids: string[]): {
		keptLocal?: boolean;
		keptFromSwaps?: boolean;
		enrichRefused?: boolean;
		enrichWhy?: string;
		enrichBoxes?: readonly { word: string; name: string }[];
	} {
		const keptFromSwaps = verbs.keptFromSwaps(ids);
		const asking = verbs.facts.enrichAs;
		if (!asking) return { keptFromSwaps };
		const stands = verbs.enrichment(asking);
		const why = stands.why(ids);
		return {
			keptFromSwaps,
			keptLocal: stands.allKeptLocal(ids),
			enrichRefused: stands.anyRefused(ids),
			...(why ? { enrichWhy: why } : {}),
			enrichBoxes: enrichBoxes()
		};
	}

	$effect(() => {
		if (session.isAdmin && verbs.facts.enrichAs) loadEnrichBoxes();
	});

	const pickField = $derived(pickFieldOf(showing));
	const drawnPickField = $derived(pickFieldOf(rowsOf));
	const drawnKind = $derived(kindOf(rowsOf));
	const picks = $derived(picksOf(page.url));

	function pickRow(row: RelatedRow) {
		if (!pickField) return;
		void goto(togglePick(page.url, { field: pickField, name: row.name }), {
			replace: true,
			reset: false
		});
	}

	const narrowing = $derived(Object.fromEntries(narrowingFor(on, id, showing)));
	const loopsAsked = $derived(words ? { ...narrowing, [NAME_WORDS]: words } : narrowing);

	const filesQuery = $derived(named ? { [fieldOf(on)]: named } : undefined);
</script>

{#snippet searchBox()}
	<WallControls
		noun={rowNoun.one}
		plural={rowNoun.many}
		bind:term={tabWords.term}
		onsettled={(typed) => tabWords.write(typed)}
	/>
{/snippet}

{#if showing === 'loops'}
	<AssetGrid
		source={LOOP_SOURCE}
		query={loopsAsked}
		{filesQuery}
		words={NAME_WORDS}
		{title}
		{icon}
		{beside}
		{titleHidden}
		{above}
		{crumbs}
		titleLevel={2}
		oncount={(found) => oncount?.(found, Boolean(words))}
		empty={emptyWords}
	>
		{#snippet tools()}
			{@render searchBox()}
		{/snippet}
	</AssetGrid>
{:else}
	<EntityGrid
		{title}
		{icon}
		{beside}
		{titleHidden}
		{above}
		{crumbs}
		drawn={rows.length + trailingHere}
		{total}
		loading={loading && !heldEmpty}
		failed={failed ?? undefined}
		{failure}
		{held}
		empty={heldEmpty && answeredEmpty !== null ? answeredEmpty : emptyWords}
		measure={settled ? paging.cards : undefined}
		page={loading && rows.length === 0 ? null : String(entrance)}
	>
		{#snippet controls()}
			{@render searchBox()}
		{/snippet}
		{#snippet pager()}
			<Pager
				offset={rowsAt}
				shown={rows.length}
				{total}
				{loading}
				noun={heldNoun.many}
				onfirst={() => settled && paging.goTo(0, total)}
				onprevious={() => settled && paging.step(-1, total)}
				onnext={() => settled && paging.step(1, total)}
				onlast={() => settled && paging.last(total)}
				onjump={(position) => settled && paging.goTo(position - 1, total)}
			/>
		{/snippet}
		{#each rows as row (row.id)}
			<EntityCard
				href={hrefFor(row)}
				name={row.name}
				locked={row.locked ?? false}
				coverAssetId={row.cover_asset_id}
				coverUploadId={row.cover_upload_id}
				coverAtMs={row.cover_at_ms}
				coverFrame={row.cover_frame}
				coverTrackId={row.cover_track_id}
				creatorName={rowsOf === 'people' ? row.name : null}
				siteName={rowsOf === 'sites' || rowsOf === 'sites_within' ? row.name : null}
				siteIcon={row.icon ?? false}
				art={row.art}
				glyph={drawnKind ? glyphOf(drawnKind) : undefined}
				detail={detailFor(row)}
				pinned={row.pinned ?? false}
				shared={row.shared}
				restricted={row.restricted}
				shared_here={row.shared_here}
				restricted_here={row.restricted_here}
				guests_off={row.guests_off}
				hidden={hiddenOf(row)}
				onsharing={session.isAdmin && wallKind ? () => verbs.askToShare([row.id]) : undefined}
				onhidden={wallKind ? () => verbs.askAboutHidden(row.id) : undefined}
				id={row.id}
				selected={selection.has(row.id)}
				onpressstart={(event) => gesture.pressStart(row.id, event)}
				onpressend={() => gesture.pressEnd()}
				onclickcapture={(event) => gesture.clicked(row.id, event)}
				picked={drawnPickField !== null && isPicked(picks, drawnPickField, row.name)}
				onpick={pickField && !nothingHere(row) ? () => pickRow(row) : undefined}
			>
				{#snippet beneath()}
					{@render under?.(row, rowsOf)}
				{/snippet}
				{#snippet byline()}
					{#if rowsOf === 'songs'}
						<SongArtists artists={row.artists ?? []} />
					{/if}
				{/snippet}
				{#snippet menu()}
					<VerbMenuItems
						ids={targetIds(row.id)}
						subjectId={row.id}
						verbs={menuVerbs(
							entityVerbs({
								isAdmin: session.isAdmin,
								count: targetIds(row.id).length,
								showingHidden: verbs.allHidden(targetIds(row.id)),
								pinned: verbs.allPinned(targetIds(row.id)),
								favorite: verbs.allFavorite(targetIds(row.id)),
								rating: verbs.sharedRating(targetIds(row.id)),
								...enrichState(targetIds(row.id)),
								handlers: verbs.handlers
							})
						)}
					/>
				{/snippet}
			</EntityCard>
		{/each}
		{#if trailingHere > 0}
			{@render after?.()}
		{/if}
	</EntityGrid>
{/if}

{#if pinnable}
	<EntitySelectionBar
		{selection}
		order={() => rows.map((row) => row.id)}
		noun={rowNoun.one}
		plural={rowNoun.many}
		showingHidden={verbs.allHidden(selection.ordered(rows.map((row) => row.id)))}
		pinned={verbs.allPinned(selection.ordered(rows.map((row) => row.id)))}
		favorite={verbs.allFavorite(selection.ordered(rows.map((row) => row.id)))}
		rating={verbs.sharedRating(selection.ordered(rows.map((row) => row.id)))}
		handlers={verbs.handlers}
		enrichBoxes={verbs.facts.enrichAs ? enrichBoxes() : []}
	/>
{/if}

{#if showing === 'songs'}
	<ArtistRenameDialog />
{/if}

{#if wallKind}
	<EntityWallFlows {verbs} />
{/if}
