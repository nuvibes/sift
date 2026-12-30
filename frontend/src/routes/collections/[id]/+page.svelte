<script lang="ts">
	import { filesSaid, sizeOf, withSize } from '$lib/entity/entity-counts';
	/* One collection: its files in the Sort by order every wall of files has, pinned first,
	 * paged like every wall. */
	import type { Crumb } from '$lib/components/common';
	import ShareDialog from '$lib/components/ShareDialog.svelte';
	import type { ShareTarget } from '$lib/library/sharing';
	import type { CoverMore, Frame } from '$lib/entity/cover-frame';
	import { onDestroy, untrack } from 'svelte';
	import { page } from '$app/state';
	import {
		ActionBar,
		ConfirmDialog,
		ContextMenu,
		Empty,
		FileVerbs,
		Pager,
		Problem,
		VerbButtons,
		VerbMenuItems,
		VerbMore
	} from '$lib/components/common';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { TILE_ID, TileGesture } from '$lib/components/common/tile-gesture.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageAbove from '$lib/components/shell/PageAbove.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import EntityHeader from '$lib/components/entity/EntityHeader.svelte';
	import { barShape, type Verb } from '$lib/components/common/verbs';
	import PickPicture from '$lib/components/entity/PickPicture.svelte';
	import EntityTabs from '$lib/components/entity/EntityTabs.svelte';
	import PickedFilter from '$lib/components/entity/PickedFilter.svelte';
	import { narrowingOf, tabsCarryingPicks } from '$lib/components/entity/picks';
	import EntityHistory from '$lib/components/entity/EntityHistory.svelte';
	import RelatedWall from '$lib/components/entity/RelatedWall.svelte';
	import TabHold, { wallOfTab } from '$lib/components/entity/TabHold.svelte';
	import {
		showing as chosenTab,
		iconOf,
		tabsFor,
		TabCounts,
		TabWords,
		type RelatedKind
	} from '$lib/entity/related.svelte';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { CollectionTags } from './chips.svelte';
	import EmptyCollection from './EmptyCollection.svelte';
	import PhoneFiles from './PhoneFiles.svelte';
	import RemoveFiles from './RemoveFiles.svelte';
	import SearchRefused from '$lib/components/shell/SearchRefused.svelte';
	import { clearWallSays, emptyWallSays } from '$lib/components/shell/wall-words';
	import { dropTarget, startAssign } from '$lib/components/common/drag-assign.svelte';
	import { dragOut } from '$lib/capture/copy-out';
	import Icon from '$lib/components/Icon.svelte';
	import {
		collections,
		contentsAsked,
		contentsSource,
		type Collection,
		type CollectionItem
	} from '$lib/library/collections.svelte';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import Tile from '$lib/components/Tile.svelte';
	import { Grid, type GridItem, type PageStart } from '$lib/grid/grid.svelte';
	import { WalkBack } from '$lib/grid/walk-back';
	import { pickedSize } from '$lib/grid/picked-size.svelte';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { WallOrder } from '$lib/components/wall-order.svelte';
	// The hover clip, shared with the search wall. See the module for why this is not the library
	// grid's whole slot-pool machine.
	import { HoverPreviews, canPreview } from '$lib/grid/hover-preview.svelte';
	import { openAsset, type Continues } from '$lib/player/asset-view';
	import { wallRun } from '$lib/components/wall-run';
	import { session } from '$lib/shell/session.svelte';
	import { askForThing } from '$lib/swap/ask.svelte';
	import { announceSkipped } from '$lib/library/bulk';
	import { addedFiles, staysPut } from '$lib/library/files-added';
	import { thing } from '$lib/components/common/toast-pieces';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { isMissing } from '$lib/api/client';
	import { thumbUrl } from '$lib/entity/art';
	import { fileArriving, stillMissing } from '$lib/components/wall-media.svelte';
	import { leaveFor } from '$lib/shell/navigation.svelte';
	import { stillHere } from '$lib/shell/still-here';
	import { deleteFromPage } from '$lib/entity/delete-from-page';
	import EntityDropZone from '$lib/components/entity/EntityDropZone.svelte';
	import { makerOf, type Maker } from '$lib/entity/enrich.svelte';
	import { setHidden } from '$lib/library/hiding';
	import { vault } from '$lib/shell/vault.svelte';

	const id = $derived(page.params.id ?? '');
	const here = stillHere(() => id);

	/* The tab is read off the address, so every tab is a real place. */
	/* History has no wall behind it, so it is kept out of `tabsFor`. */
	const HISTORY = 'history';

	const asked = $derived(page.url.searchParams.get('show'));
	const showingHistory = $derived(asked === HISTORY);
	const shown = $derived<RelatedKind>(chosenTab('collection', asked));
	const fileWords = new TabWords();

	/* The numbers beside the tab words: all of them in one request, and whatever the wall on
	   screen found beating the map for its own tab. */
	const counts = new TabCounts();
	$effect(() => counts.follow('collection', id));
	/* The strip's numbers follow the library as its walls do: History has no wall to report one. */
	reloadOnLibraryChange(() => counts.refresh());

	let collection = $state<Collection | null>(null);

	/* WHO MADE IT, for the line under the name. */
	let madeBy = $state<Maker | null>(null);
	let madeByFor = $state('');
	$effect(() => {
		const one = id;
		if (!one || madeByFor === one) return;
		madeByFor = one;
		void makerOf('collection', one).then((held) => {
			if (madeByFor === one) madeBy = held;
		});
	});
	/* Items move under the cursor, the same as everywhere else. */
	const previews = new HoverPreviews();
	onDestroy(() => previews.dispose());
	/* A page at a time, as every wall of files pages; its rows are the route's own. */
	const grid = $derived(new Grid(contentsSource(id)));
	const items = $derived(grid.items as unknown as CollectionItem[]);
	/* The picks' own total while words or a bar filter narrow them further. */
	let pickedTotal = $state<number | null>(null);

	/* The address's filters, keyed so only a change of them re-reads; `narrowing` is the picks. */
	const filters = $derived(contentsAsked(page.url));
	const filtersKey = $derived(JSON.stringify(filters));
	const narrowing = $derived(narrowingOf(page.url));
	const narrowed = $derived(Object.keys(narrowing).length > 0);
	const searched = $derived(Object.keys(filters).some((name) => !(name in narrowing)));
	const filtered = $derived(Object.keys(filters).some((one) => one !== 'q' && !(one in narrowing)));
	/* The order as every wall of files asks it, pinned first, which also keeps the grid from
	   continuing after a row the route cannot find. */
	const wallOrder = new WallOrder({
		query: () => ({}),
		source: () => contentsSource(id),
		fixedSort: () => undefined,
		pinnable: () => true
	});
	const query = $derived({ ...wallOrder.fullQuery, ...filters });
	/* How many files the wall found: a phone's is a wall of its own (`PhoneFiles`), which says. */
	let foundOnPhone = $state<number | null>(null);
	const found = $derived(
		phoneWidth.yes ? foundOnPhone : grid.loaded > 0 || !grid.loading ? grid.total : null
	);
	/* The tab's number: the whole, or what the picks left, never what the words found. */
	const wholeFiles = $derived(
		searched
			? ((narrowed ? pickedTotal : collection?.item_count) ?? undefined)
			: (found ?? undefined)
	);

	const tabs = $derived([
		...tabsFor('collection', id, `/collections/${id}`, {
			...counts.current,
			files: wholeFiles
		}),
		/* And it wears its number: the strip is a MAP of what this page can show, and one bare
		   word on a row of numbered ones reads as a tab nobody has looked at yet. */
		{
			id: HISTORY,
			label: 'History',
			icon: 'history' as const,
			href: `/collections/${id}?show=${HISTORY}`,
			count: counts.current.history
		}
	]);
	let rowFailed = $state(false);
	let rowFailure: unknown = $state(null);
	const failed = $derived(rowFailed || grid.failed !== null);
	const failure = $derived(rowFailed ? rowFailure : grid.failure);
	/* The server said there is no such collection for this account (a 404 means "no such id" and
	   "not yours" alike). */
	let missing = $state(false);
	let confirming = $state<CollectionItem[]>([]);

	/* Picking several, the way every other wall does it: a press held on a tile starts a
	   selection and a sweep across its neighbours extends it (`TileGesture`), the bar rises with
	   a count, and the drag out of the window carries everything picked. */
	const selection = new Selection();
	const gesture = new TileGesture(selection, () => order);
	/* How big the picked files are, beside the bar's count. */
	const pickedBytes = pickedSize(() => [...selection.ids]);

	/* Escape clears the picks and Ctrl+Z takes back the last one, from wherever focus is: the
	   same window-level handling the grid has, for the same reason: the last click left focus on
	   a tile or nowhere, and a handler on the wall would only hear it while the wall had focus. */
	function onEscape(event: KeyboardEvent) {
		if (gesture.undoKeys(event)) {
			event.preventDefault();
			event.stopPropagation();
			return;
		}
		if (event.key !== 'Escape') return;
		if (gesture.escaped(event)) event.stopPropagation();
	}
	let confirmOpen = $state(false);
	let confirmVault = $state(false);

	/* What this page can do to this Collection, behind the one door every entity page wears. */
	const options = $derived<Verb[]>(
		!session.isAdmin || !collection
			? askForThing(session.isAdmin, 'collection', collection)
			: [
					collection.vault
						? {
								id: 'unhide',
								label: 'Unhide',
								icon: 'visibility' as const,
								run: () => void reveal()
							}
						: {
								id: 'hide',
								label: 'Hide',
								icon: 'visibility_off' as const,
								run: () => (confirmVault = true)
							},
					/* As on a person's and a Site's page: the wall's Share, from the thing itself. */
					{
						id: 'share',
						label: 'Edit sharing',
						icon: 'group' as const,
						run: () => (shareOpen = true)
					}
				]
	);
	/* Sharing a collection shares the files in it, and keeps doing so as more are added. */
	let shareOpen = $state(false);
	const shareTarget = $derived<ShareTarget | null>(
		collection ? { type: 'collection', id: collection.id, label: collection.name } : null
	);

	let scroller = $state<HTMLElement | null>(null);
	let contentBox = $state<HTMLElement | null>(null);

	/* The bar while Files shows (`RelatedWall` publishes for the rest). */
	const mine = Symbol('collection-files');

	$effect(() => {
		if (shown !== 'files' || phoneWidth.yes) return;
		/* The query language filters this wall as it does a person's Files tab. */
		screenBar.publish(mine, {
			query: collection ? { collections: collection.name } : undefined,
			filterable: true,
			resizable: true,
			playable: true,
			sorts: wallOrder.sortOptions,
			sort: wallOrder.sort,
			onSort: (next) => wallOrder.choose(next)
		});
	});

	$effect(() => () => screenBar.release(mine));

	const byId = $derived(new Map(items.map((item) => [item.id, item])));
	/* What the page draws: the grid holds the next page's first row beyond it. */
	const order = $derived(grid.rows.flatMap((row) => row.tiles.map((tile) => tile.id)));

	/* Measured as the walls of files measure, so a page holds the same whole screens. */
	function measure() {
		if (!scroller || !contentBox) return;
		if (scroller.clientHeight === 0 || contentBox.clientWidth === 0) return;
		const style = getComputedStyle(contentBox);
		const padding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
		const vertical = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
		grid.containerWidth = Math.max(0, contentBox.clientWidth - padding);
		grid.screenHeight = Math.max(0, scroller.clientHeight - vertical);
	}

	function watchSize(parts: { scroller: HTMLElement; content: HTMLElement }): () => void {
		scroller = parts.scroller;
		contentBox = parts.content;
		measure();
		if (typeof ResizeObserver === 'undefined') return () => {};
		const observer = new ResizeObserver(() => measure());
		observer.observe(parts.scroller);
		observer.observe(parts.content);
		return () => observer.disconnect();
	}

	// A new collection is a new grid, measured before it asks.
	$effect(() => {
		void grid;
		untrack(measure);
	});

	/* Where the page begins, for the question it was turned on; a new question starts at the
	   top. */
	const question = $derived(`${id}\n${JSON.stringify(query)}`);
	let start = $state<{ for: string; at: PageStart }>({ for: '', at: { at: 0 } });
	const from = $derived<PageStart>(start.for === question ? start.at : { at: 0 });
	const walk = new WalkBack();

	function turnTo(next: PageStart) {
		walk.forget();
		start = { for: question, at: next };
	}

	function walkTo(next: () => PageStart) {
		if (start.for !== question) walk.forget();
		start = { for: question, at: next() };
	}

	/* As every wall of files asks (`Grid.ask`): a new page size alone reads only what it lacks. */
	$effect(() => {
		const asked = query;
		const now = question;
		const at = from;
		void grid.pageRows;
		if (phoneWidth.yes) return;
		untrack(() => {
			if (grid.ask(now, asked, at) !== null && scroller) scroller.scrollTop = 0;
		});
	});

	/* Next and Previous walk the wall's order, past the page through the same question. The reader
	   is made of values (`wallRun`): the file view keeps it after this page is gone. */
	function asNeighbour(item: { id: string; media_type: string }) {
		return { id: item.id, runs: item.media_type === 'video' || item.media_type === 'gif' };
	}

	function openHere(opened: string) {
		const more: Continues = wallRun({
			source: grid.source,
			query,
			from: grid.offset,
			total: grid.total,
			shuffles: false
		});
		openAsset(opened, items.map(asNeighbour), undefined, undefined, more);
	}

	$effect(() => {
		// Read here so the picks' total follows the filters as well as the collection.
		void filtersKey;
		void refresh(id);
	});

	/* Its own loader rather than `EntitySubject`: the row and the files are two reads, and a
	   re-read never blanks the header. */
	reloadOnLibraryChange(reread);

	/* Which re-read is the latest. A pick moves the filtering while an earlier read is in flight, and
	   the slower answer for picks already taken off must not land over the current one. */
	let asking = 0;

	/* The row and the picks' total; the files are the grid's. */
	async function refresh(collectionId: string) {
		if (!collectionId) return;
		const ask = (asking += 1);
		const picksOnly = searched && narrowed ? narrowing : null;
		rowFailed = false;
		// The last one's name, picture and verbs do not stand over the next one.
		untrack(() => {
			if (!collection || collection.id === collectionId) return;
			collection = null;
			pickedTotal = null;
		});
		try {
			const row = await collections.one(collectionId);
			const picked = picksOnly && (await collections.contents(collectionId, 1, 0, picksOnly));
			if (ask !== asking) return;
			collection = row;
			pickedTotal = picked ? picked.total : null;
			missing = false;
		} catch (error) {
			if (ask !== asking) return;
			missing = isMissing(error);
			[rowFailed, rowFailure] = [!missing, error];
		}
	}

	/* Both, the page held where it is. */
	async function reread(taken = false) {
		await Promise.all([refresh(id), phoneWidth.yes ? null : grid.reread(query, taken)]);
	}

	/** A write's answer, kept only where it is about the collection still on screen. */
	function keep(row: Collection) {
		if (here.about(row.id)) collection = row;
	}

	/** Whether the picture chooser is open. Opened by the pencil on the cover. */
	let pickingPicture = $state(false);

	/* Bound to its own id: the header's Undo may be pressed once another collection is on screen. */
	const coverOf =
		(one: string) => async (assetId: string | null, atMs: number | null, more?: CoverMore) => {
			keep(await collections.setCover(one, assetId, atMs, more));
		};

	async function makeCover(
		assetId: string,
		atMs: number | null = null,
		frame: Frame | null = null
	) {
		try {
			keep(await collections.setCover(id, assetId, atMs, { frame }));
			toasts.show('Cover set', { tone: 'success' });
		} catch (error) {
			toasts.show("That picture couldn't be used as the cover", { tone: 'error', failure: error });
		}
	}

	async function uploadCover(file: File) {
		keep(await collections.uploadCover(id, file));
		toasts.show('Cover set', { tone: 'success' });
	}

	/** Take these out of the collection, once the question below has been answered. */
	function askToRemoveIds(ids: string[]) {
		confirming = ids.flatMap((one) => byId.get(one) ?? []);
		if (confirming.length > 0) confirmOpen = true;
	}

	/* A phone's wall holds its own tiles, so it is told which of them went. */
	let takeOff: ((ids: string[]) => void) | null = null;
	function askToRemoveFiles(files: GridItem[], gone: (ids: string[]) => void) {
		takeOff = gone;
		confirming = files as unknown as CollectionItem[];
		if (files.length > 0) confirmOpen = true;
	}

	/** Everything picked when this tile is part of it, otherwise this one, as on every wall. */
	function targetIds(one: string): string[] {
		return selection.has(one) ? selection.ordered(order) : [one];
	}

	/* The verbs only a collection has (the cover, membership), appended to `FileVerbs`' list so
	 * the menu and the bar render one declaration. */
	function ownVerbs(item: CollectionItem): Verb[] {
		if (!session.isAdmin) return [];
		return [
			{
				id: 'cover',
				label: collection?.cover_asset_id === item.id ? 'This is the cover' : 'Choose as the cover',
				icon: 'star',
				singleOnly: true,
				disabled: collection?.cover_asset_id === item.id,
				why: 'This file is already the cover',
				run: () => void makeCover(item.id)
			},
			removeVerb
		];
	}

	/** Out of this Collection, and out of nothing else. Offered on both surfaces, worded once. */
	const removeVerb: Verb = {
		id: 'remove-from-collection',
		label: 'Remove from this Collection',
		icon: 'close',
		run: (ids) => askToRemoveIds(ids)
	};

	async function removeItem() {
		const taken = confirming;
		if (taken.length === 0) return;
		const one = id;
		const notRemoved =
			taken.length === 1
				? "That file couldn't be removed from this Collection"
				: "Some files couldn't be removed from this Collection";
		try {
			const done = await collections.removeItems(
				one,
				taken.map((item) => item.id)
			);
			if (done.skipped === 0 && here.about(one)) {
				selection.clear();
				if (phoneWidth.yes) takeOff?.(taken.map((item) => item.id));
			}
			if (here.about(one)) await reread();
			/* A refused write comes back counted as skipped, not thrown. */
			if (done.skipped > 0) toasts.show(notRemoved, { tone: 'error', failure: done.failure });
		} catch (error) {
			toasts.show(notRemoved, { tone: 'error', failure: error });
		} finally {
			if (confirming === taken) confirming = [];
		}
	}

	async function addDropped(assetIds: string[]) {
		const one = id;
		try {
			const done = await collections.add(one, assetIds);
			toasts.show(
				done.changed === 0
					? 'Already in this Collection'
					: ['Added ', addedFiles(done), staysPut(done)],
				{ tone: 'success' }
			);
			announceSkipped(done);
			if (here.about(one)) await reread();
		} catch (error) {
			toasts.show("Those files couldn't be added", { tone: 'error', failure: error });
		}
	}

	/* Deleting the collection. The files in it are untouched: a collection is a grouping, so
	 * what goes is the grouping and its membership rows. */
	const removeCollection = () =>
		deleteFromPage('collection', collection, (one) => collections.remove(one), here);

	/* What the two below are about, in one place: the noun the sentence uses, its plural being
	   the obvious one, and the write itself. */
	const hiddenAs = $derived({
		noun: 'Collection',
		stays: vault.unlocked,
		named: (one: string) => (collection ? thing('collection', one, collection.name) : undefined),
		set: (one: string, flag: boolean) => collections.setVault(one, flag)
	});

	/* Hiding a collection, and bringing it back, through the ONE mechanism that does it. */
	async function conceal() {
		const one = id;
		const moved = await setHidden([one], true, hiddenAs);
		// Away from a page that is about to stop answering: hidden, it is a 404 for you.
		if (moved.length > 0 && here(one)) await leaveFor('/collections');
	}

	/* The tags on this Collection, as every other kind of thing carries them. */
	const chips = new CollectionTags();
	$effect(() => {
		const wanted = id;
		untrack(() => void chips.read(wanted));
	});

	/* This account's own opinion of the collection. */
	async function heart(favorite: boolean) {
		try {
			const one = id;
			await collections.setFavorite(one, favorite);
			if (collection?.id === one) collection = { ...collection, favorite };
		} catch (error) {
			toasts.show("Your favorite couldn't be saved", { tone: 'error', failure: error });
		}
	}

	async function rate(rating: number | null) {
		try {
			const one = id;
			await collections.setRating(one, rating);
			if (collection?.id === one) collection = { ...collection, rating };
		} catch (error) {
			toasts.show("Your rating couldn't be saved", { tone: 'error', failure: error });
		}
	}

	const chipsForHeader = $derived(chips.held.map((tag) => ({ id: tag.id, name: tag.name })));

	function setTag(tagId: string, add: boolean) {
		const one = id;
		return chips.set(one, tagId, add, () => here.about(one));
	}

	/* Re-read immediately: the header's own Hide or Stop hiding is drawn off the row it holds. */
	async function reveal() {
		const one = id;
		const moved = await setHidden([one], false, hiddenAs);
		if (moved.length > 0 && here.about(one)) await reread();
	}

	/* How big the WHOLE collection is, for the line under its name: that line is about the
	   collection, not about what the picks left on the wall. */
	const wholeCount = $derived(
		narrowed || searched || found === null ? (collection?.item_count ?? found ?? 0) : found
	);
	/* How big those files are, off the record, and only while the line's number IS the record's:
	   an add or a removal moves the wall's count before the record is read again, and a size of
	   the files before it beside a count of the files after it would describe neither. */
	/* Nothing is said until the row or the wall has answered: a stand-in "0 files" would be
	   drawn and then replaced. */
	const countKnown = $derived(collection !== null || found !== null);
	const wholeBytes = $derived(
		collection && wholeCount === collection.item_count ? sizeOf(collection) : null
	);

	const target = $derived(
		dropTarget({ kind: 'asset', targetId: id, onassign: session.isAdmin ? addDropped : undefined })
	);
	/* The trail, drawn by the frame's band above the identity band. */
	const crumbs = $derived<Crumb[]>([
		{ label: 'Collections', href: '/collections' },
		{ label: collection?.name ?? '' }
	]);
</script>

<svelte:window onkeydown={onEscape} />

<svelte:head><title>Collection</title></svelte:head>

<!-- A link dropped anywhere on this page is fetched and filed under it, exactly as one
     dropped on its card on the wall is. Only while there IS one: a page still settling
     has no id to aim at. See `EntityDropZone`. -->
{#if collection}
	<EntityDropZone kind="collection" id={collection.id} name={collection.name} />
{/if}

{#snippet tabStrip()}
	<!-- Drawn with its numbers, so a number landing never widens a tab under the hand. -->
	{#if counts.answered}
		<EntityTabs
			tabs={tabsCarryingPicks(tabs, page.url)}
			current={showingHistory ? HISTORY : shown}
			label="What to show for {collection?.name ?? 'this Collection'}"
		/>
	{/if}
	<!-- The cards picked on the tabs, counted, and the press that filters the Files tab to
	     them. Draws nothing while nothing is picked. See `picks.ts`. -->
	<PickedFilter />
{/snippet}

<!--
	Who this page is about, drawn on EVERY tab: whose collection it is does not change with what is
	being shown OF it.
-->
{#snippet identity()}
	<EntityHeader
		{options}
		optionIds={[id]}
		icon={iconOf('collection')}
		kind="collection"
		mayEdit={session.isAdmin && collection !== null}
		deleteWord="Collection"
		ondelete={session.isAdmin ? removeCollection : undefined}
		name={collection?.name ?? ''}
		onpicture={() => (pickingPicture = true)}
		oncover={coverOf(id)}
		coverHref={`/collections/${id}`}
		coverAssetId={collection?.cover_asset_id ?? null}
		coverUploadId={collection?.cover_upload_id ?? null}
		coverAtMs={collection?.cover_at_ms ?? null}
		coverFrame={collection?.cover_frame ?? null}
		art={collection?.art ?? null}
		counts={countKnown ? withSize(filesSaid(wholeCount), wholeCount, wholeBytes) : undefined}
		oCount={collection?.o_count}
		favorite={collection?.favorite ?? false}
		rating={collection?.rating ?? null}
		onfavorite={collection ? (next) => void heart(next) : undefined}
		onrate={collection ? (next) => void rate(next) : undefined}
		tags={chipsForHeader}
		{madeBy}
		ontag={session.isAdmin && collection ? (tag) => setTag(tag.id, true) : undefined}
		onuntag={session.isAdmin && collection ? (tagId) => setTag(tagId, false) : undefined}
	></EntityHeader>
{/snippet}

<!--
	The drop handlers sit on the frame rather than on a chip, because the target here is the whole
	collection: there is one of it, and a strip to aim at would be a second, smaller place to miss.
-->
<!--
	The Files tab, which is this screen's own wall, and every other tab, which is the shared one.
-->
{#if missing}
	<!-- No header, no tabs and no verbs: a collection that is not there has nothing to act on. -->
	<Empty scope="page" icon="box" title="That Collection isn't here">
		It may have been deleted.
	</Empty>
{:else if showingHistory}
	<!-- The thread, in the frame every other screen uses. -->
	<!-- History draws the identity and the tab strip in the shape every other tab does
	     (`PageAbove`, then the strip as the heading row), so the strip stands at one height
	     on every tab. -->
	<EntityHistory
		{crumbs}
		{identity}
		tabs={tabStrip}
		subject="collection"
		{id}
		name={collection?.name}
	/>
{:else}
	<TabHold tab={shown} wallOf={wallOfTab}>
		{#snippet surface(tab, arrived)}
			{#if tab === 'files' && phoneWidth.yes}
				<PhoneFiles
					{id}
					{collection}
					{crumbs}
					{identity}
					tabs={tabStrip}
					tools={fileTools}
					empty={searched
						? emptyWallSays('files', fileWords.asked, filtered, '')
						: narrowed
							? 'No file here matches everything you picked'
							: 'Nothing in here yet'}
					oncount={(total) => {
						foundOnPhone = total;
						arrived();
					}}
					oncover={(one) => void makeCover(one)}
					onremove={askToRemoveFiles}
				/>
			{:else if tab === 'files'}
				<div
					{@attach () => {
						// The files are the page's own read, so they have arrived once it is not reading.
						if (!grid.loading) arrived();
					}}
					class="drop"
					class:dropping={target.over}
					role="region"
					aria-label="Collection contents"
					ondragenter={target.handlers.ondragenter}
					ondragover={target.handlers.ondragover}
					ondragleave={target.handlers.ondragleave}
					ondrop={target.handlers.ondrop}
				>
					<!--
						Every verb, and every sheet behind it, from the one host the library grid draws
						from.
					-->
					<FileVerbs
						{items}
						pinnable
						around={{
							lookup: (one) => byId.get(one),
							selection,
							setState: (one, state) => {
								/* The pin is carried with the heart and the stars, which the grid's own version does
							   not do (it re-reads instead). A collection's row HAS the field, so moving it here
							   is what makes the mark appear on the press rather than a round trip later. */
								grid.items = grid.items.map((each) =>
									each.id === one
										? {
												...each,
												favorite: state.favorite,
												rating: state.rating,
												pinned: state.pinned ?? each.pinned
											}
										: each
								);
							},
							forget: (one) => grid.forget(one),
							refresh: () => void reread()
						}}
					>
						{#snippet children(verbs)}
							<PageFrame
								{crumbs}
								footer={grid.total > 0 || grid.loading ? pagerFooter : undefined}
								onbody={watchSize}
							>
								{#snippet floating()}
									<!--
										The bar every wall raises over a selection, drawing the
										declared verbs and nothing hand-written: there is no markup
										here for a button to be added to, which is what stops this bar
										and the menu below coming to mean different things.
									-->
									{@const on = selection.ordered(order)}
									{@const shape = barShape([
										...verbs.bar(on),
										...(session.isAdmin ? [removeVerb] : [])
									])}

									<ActionBar
										count={selection.count}
										noun="file"
										total={order.length}
										onselectall={async () => selection.toggleAll(order)}
										onclear={() => selection.clear()}
										{...pickedBytes.bar}
									>
										{#snippet actions()}
											<VerbButtons ids={on} verbs={shape.named} />
										{/snippet}
										{#snippet overflow()}
											<VerbMore ids={on} verbs={shape.rest} noun="file" door={shape.door} />
										{/snippet}
									</ActionBar>
								{/snippet}
								{#snippet header()}
									<!-- The identity band above the heading, in the same slot and the same order `EntityGrid`
						     puts it in on the other four entity pages. A person, a site, a Photo Set and a collection
						     are the same kind of place and say so the same way. -->
									<PageAbove>{@render identity()}</PageAbove>
									<PageHeader
										title="Files"
										icon="browse"
										level={2}
										titleHidden
										count={grid.total}
										beside={tabStrip}
									>
										{#snippet controls()}
											{@render fileTools()}
										{/snippet}
									</PageHeader>
								{/snippet}

								{#if failed}
									<Problem {failure} message="This Collection couldn't be loaded." />
								{:else if grid.refused && !grid.loading && items.length === 0}
									<SearchRefused reason={grid.refused} icon="box" />
								{:else if !grid.loading && items.length === 0 && searched}
									<Empty
										scope="page"
										icon="box"
										title={emptyWallSays('files', fileWords.asked, filtered, '')}
									>
										{clearWallSays(fileWords.asked, filtered)} to see the whole Collection.
									</Empty>
								{:else if !grid.loading && items.length === 0}
									<EmptyCollection {narrowed} />
								{:else}
									<!-- Browse's paging, rows and tile, drawn here because the drop and the verbs are this
									     screen's own; the order is the server's and never re-sorted. -->
									<div class="wall">
										{#each grid.rows as row, rowIndex (rowIndex)}
											<div class="row" style:height="{row.height}px" style:gap="{grid.gutter}px">
												{#each row.tiles as placed (placed.id)}
													{@const item = byId.get(placed.id)}
													{#if item}
														<!-- Draggable out of Sift as everywhere. No buttons on a tile as narrow as 110. -->
														<div
															{...{ [TILE_ID]: item.id }}
															class="slot"
															draggable="true"
															role="listitem"
															ondragstart={(event) => {
																if (
																	dragOut(event, {
																		id: item.id,
																		filename: item.original_filename ?? item.id
																	})
																)
																	return;
																// A drag of something picked carries everything picked, as on every wall.
																startAssign(event, {
																	kind: 'asset',
																	ids: selection.has(placed.id)
																		? selection.ordered(order)
																		: [placed.id]
																});
															}}
															onpointerdown={(event) => gesture.pressStart(item.id, event)}
															onpointerup={() => gesture.pressEnd()}
															onpointerleave={() => gesture.pressEnd()}
															onpointercancel={() => gesture.pressEnd()}
															onclickcapture={(event) => gesture.clicked(item.id, event)}
														>
															<!--
																Named `tileMenu` and passed by name,
																NOT declared as `{#snippet items()}`.
															-->
															{#snippet tileMenu()}
																<!-- This wall's rows first (the arrows are the keyboard's way to the order), then
																     every file verb, both through `VerbMenuItems`. -->
																<VerbMenuItems
																	ids={targetIds(item.id)}
																	subjectId={item.id}
																	heading={filesSaid(targetIds(item.id).length)}
																	verbs={[
																		...ownVerbs(item),
																		...verbs.menu(targetIds(item.id), item.id)
																	]}
																/>
															{/snippet}
															<ContextMenu items={tileMenu}>
																<Tile
																	{item}
																	picked={selection.has(item.id)}
																	width={placed.width}
																	height={placed.height}
																	thumbSrc={item.thumb ? thumbUrl(item) : undefined}
																	previewSrc={previews.srcFor(item.id)}
																	playing={previews.playing(item.id)}
																	importing={fileArriving(item)}
																	placeholder={stillMissing(item)}
																	pinnable
																	onopen={openHere}
																	onhover={(id, hovering) =>
																		previews.enter(item, hovering, canPreview(item))}
																/>
															</ContextMenu>
														</div>
													{/if}
												{/each}
											</div>
										{/each}
									</div>
								{/if}
							</PageFrame>
						{/snippet}
					</FileVerbs>
				</div>
			{:else}
				<RelatedWall
					on="collection"
					{id}
					named={collection?.name}
					showing={tab}
					title={tabs.find((one) => one.id === tab)?.label ?? ''}
					icon={tabs.find((one) => one.id === tab)?.icon ?? 'browse'}
					beside={tabStrip}
					titleHidden
					above={identity}
					oncount={(total, searched) => {
						if (!searched) counts.saw(tab, total);
						arrived();
					}}
				/>
			{/if}
		{/snippet}
	</TabHold>
{/if}

{#snippet fileTools()}
	<WallControls
		noun="file"
		plural="files"
		bind:term={fileWords.term}
		onsettled={(typed) => fileWords.write(typed)}
	/>
{/snippet}

{#snippet pagerFooter()}
	<Pager
		offset={grid.offset}
		shown={grid.wall.tiles.length}
		total={grid.total}
		loading={grid.loading && grid.loaded === 0}
		onfirst={() => turnTo({ at: 0 })}
		onprevious={() => walkTo(() => walk.previous(grid, grid.source.anchored))}
		onnext={() => walkTo(() => walk.next(grid))}
		onlast={() => turnTo({ last: true })}
		onjump={(position) => turnTo({ at: Math.max(0, position - 1) })}
	/>
{/snippet}

<ShareDialog bind:open={shareOpen} targets={shareTarget ? [shareTarget] : []} />

<ConfirmDialog
	bind:open={confirmVault}
	title={collection ? `Hide "${collection.name}"?` : 'Hide this Collection?'}
	consequence={'The Collection and everything in it disappear from every list, count and search on your screens. Nothing is deleted or moved, and unlocking Hidden with your PIN shows the Collection again.'}
	confirmLabel="Hide"
	onconfirm={conceal}
/>

<RemoveFiles bind:open={confirmOpen} files={confirming} onconfirm={removeItem} />

<!-- The pencil's sheet. The same files this Collection holds, and the same route the right-click
     menu on a tile already writes through: one way to set a cover, reached from two places. -->
<PickPicture
	bind:open={pickingPicture}
	name={collection?.name ?? 'this Collection'}
	query={{ collection: id }}
	current={collection?.cover_asset_id ?? null}
	onpick={makeCover}
	onupload={uploadCover}
/>

<style>
	/* The whole screen is the drop target, so this wraps the frame rather than sitting inside
	 * it. */
	.drop {
		display: flex;
		block-size: 100%;
		min-block-size: 0;
		/* An OUTLINE inside the edge, never a border: a border takes a pixel of room on every
		   side, and would put the identity band and the tab strip on this tab 1px lower than on
		   every other tab of the page. */
		outline: 1px solid transparent;
		outline-offset: -1px;
		border-radius: var(--radius-md);
	}

	.drop.dropping {
		outline-color: var(--sift-accent);
	}

	/* Room for the top row's ring and hover lift, as the grid's scroller keeps. */
	.wall {
		padding-block-start: var(--space-2);
	}

	.row {
		display: flex;
		margin-bottom: var(--grid-gutter);
	}

	.slot {
		position: relative;
		flex: none;
	}
</style>
