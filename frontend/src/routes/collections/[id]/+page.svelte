<script lang="ts">
	import { filesSaid, sizeOf, withSize } from '$lib/entity/entity-counts';
	/* One collection: its files in the Sort by order every wall of files has, pinned first,
	 * paged like every wall. */
	import type { Crumb } from '$lib/components/common';
	import ShareDialog from '$lib/components/ShareDialog.svelte';
	import type { ShareTarget } from '$lib/library/sharing';
	import type { CoverMore, Frame } from '$lib/entity/cover-frame';
	import { untrack } from 'svelte';
	import { page } from '$app/state';
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import { ConfirmDialog, Empty, Problem } from '$lib/components/common';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageAbove from '$lib/components/shell/PageAbove.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import EntityHeader from '$lib/components/entity/EntityHeader.svelte';
	import type { Verb } from '$lib/components/common/verbs';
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
	import { clearWallSays, emptyWallSays } from '$lib/components/shell/wall-words';
	import { dropTarget } from '$lib/components/common/drag-assign.svelte';
	import {
		collections,
		contentsAsked,
		contentsSource,
		type Collection
	} from '$lib/library/collections.svelte';
	import { libraryChanges, reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import type { GridItem, WallHandle } from '$lib/grid/grid.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { askForThing } from '$lib/swap/ask.svelte';
	import { announceSkipped } from '$lib/library/bulk';
	import { addedFiles, staysPut } from '$lib/library/files-added';
	import { thing } from '$lib/components/common/toast-pieces';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { isMissing } from '$lib/api/client';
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
	const showingFiles = $derived(shown === 'files' && !showingHistory);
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
	/* The picks' own total, where the wall is not there to say it or has narrowed further. */
	let picked = $state<{ for: string; total: number } | null>(null);

	/* The address's filters, keyed so only a change of them re-reads; `narrowing` is the picks. */
	const filters = $derived(contentsAsked(page.url));
	const filtersKey = $derived(JSON.stringify(filters));
	const narrowing = $derived(narrowingOf(page.url));
	const narrowed = $derived(Object.keys(narrowing).length > 0);
	const searched = $derived(Object.keys(filters).some((name) => !(name in narrowing)));
	const filtered = $derived(Object.keys(filters).some((one) => one !== 'q' && !(one in narrowing)));
	const picksKey = $derived(`${id}\n${JSON.stringify(narrowing)}`);
	const pickedTotal = $derived(picked?.for === picksKey ? picked.total : null);
	/* How many files the wall found, while there is a wall of them to say. */
	let counted = $state<{ for: string; total: number } | null>(null);
	const found = $derived(showingFiles && counted?.for === id ? counted.total : null);
	/* The tab's number: the whole, or what the picks left, never what the words found. */
	const wholeFiles = $derived(
		(searched || found === null ? (narrowed ? pickedTotal : collection?.item_count) : found) ??
			undefined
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
	/** The last read of its row, where it failed. */
	let unread = $state<{ for: string; failure: unknown } | null>(null);
	const rowUnread = $derived(unread?.for === id);
	/* The server said there is no such collection for this account (a 404 means "no such id" and
	   "not yours" alike). */
	let missing = $state(false);
	let confirming = $state<GridItem[]>([]);
	let confirmOpen = $state(false);
	let confirmVault = $state(false);

	const UNREAD = "This Collection couldn't be loaded.";
	const ALREADY_COVER = 'This file is already the cover';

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

	$effect(() => {
		// Read here so the picks' total follows the filters as well as the collection.
		void filtersKey;
		void refresh(id);
	});

	/* Its own loader rather than `EntitySubject`: the row and the files are two reads, and a
	   re-read never blanks the header. */
	reloadOnLibraryChange(() => refresh(id));

	/* Which re-read is the latest. A pick moves the filtering while an earlier read is in flight, and
	   the slower answer for picks already taken off must not land over the current one. */
	let asking = 0;

	/* The row and the picks' total; the files are the wall's. */
	async function refresh(collectionId: string) {
		if (!collectionId) return;
		const ask = (asking += 1);
		const picks =
			narrowed && (searched || !showingFiles) ? { key: picksKey, asked: narrowing } : null;
		// The last one's name, picture and verbs do not stand over the next one.
		untrack(() => {
			if (!collection || collection.id === collectionId) return;
			collection = null;
		});
		try {
			const row = await collections.one(collectionId);
			const left = picks && (await collections.contents(collectionId, 1, 0, picks.asked));
			if (ask !== asking) return;
			collection = row;
			if (picks && left) picked = { for: picks.key, total: left.total };
			[missing, unread] = [false, null];
		} catch (error) {
			if (ask !== asking) return;
			missing = isMissing(error);
			unread = missing ? null : { for: collectionId, failure: error };
		}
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

	/* The wall holds its own tiles, so it is told which of them went. */
	let takeOff: ((ids: string[]) => void) | null = null;
	/** Take these out of the collection, once the question below has been answered. */
	function askToRemoveFiles(files: GridItem[], gone: (ids: string[]) => void) {
		takeOff = gone;
		confirming = files;
		if (files.length > 0) confirmOpen = true;
	}

	/* The verbs only a collection has, the cover and membership: over the shared ones in the menu,
	   and in the bar for all but the cover, which is one file's. */
	function ownVerbs(rows: string[], wall: WallHandle): Verb[] {
		if (!session.isAdmin) return [];
		const cover = collection?.cover_asset_id;
		const isCover = rows.length === 1 && rows[0] === cover;
		return [
			{
				id: 'cover',
				label: isCover ? 'This is the cover' : 'Choose as the cover',
				icon: 'star',
				singleOnly: true,
				disabled: isCover,
				why: ALREADY_COVER,
				run: ([one]) => {
					// Opened on the cover with others picked: chosen again, it would lose its frame.
					if (one === cover) toasts.show(ALREADY_COVER);
					else void makeCover(one);
				}
			},
			{
				id: 'remove-from-collection',
				label: 'Remove from this Collection',
				icon: 'close',
				run: (ids) =>
					askToRemoveFiles(
						ids.flatMap((one) => wall.row(one) ?? []),
						(gone) => gone.forEach(wall.forget)
					)
			}
		];
	}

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
			if (done.skipped === 0 && here.about(one)) takeOff?.(taken.map((item) => item.id));
			libraryChanges.changed();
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
			libraryChanges.changed();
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
		if (moved.length > 0 && here.about(one)) await refresh(one);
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
						counted = { for: id, total };
						arrived();
					}}
					oncover={(one) => void makeCover(one)}
					onremove={askToRemoveFiles}
				/>
			{:else if tab === 'files'}
				<!-- The whole tab takes a drop: the target is the collection, and a strip to aim at would
				     be a second, smaller place to miss. -->
				<div
					class="drop"
					class:dropping={target.over}
					role="region"
					aria-label="Collection contents"
					ondragenter={target.handlers.ondragenter}
					ondragover={target.handlers.ondragover}
					ondragleave={target.handlers.ondragleave}
					ondrop={target.handlers.ondrop}
				>
					{#if rowUnread}
						<PageFrame {crumbs}>
							{#snippet header()}
								<PageAbove>{@render identity()}</PageAbove>
								<PageHeader title="Files" level={2} titleHidden beside={tabStrip} />
							{/snippet}
							<Problem failure={unread?.failure} message={UNREAD} />
						</PageFrame>
					{:else}
						{#key id}
							<AssetGrid
								source={contentsSource(id)}
								query={{}}
								filesQuery={collection ? { collections: collection.name } : undefined}
								title="Files"
								titleLevel={2}
								titleHidden
								icon="box"
								beside={tabStrip}
								above={identity}
								{crumbs}
								tools={fileTools}
								{nothing}
								oncount={(total) => {
									counted = { for: id, total };
									arrived();
								}}
								pinnable
								extraVerbs={ownVerbs}
							/>
						{/key}
					{/if}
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

{#snippet nothing(failure?: unknown)}
	{#if failure}
		<Problem {failure} message={UNREAD} />
	{:else if found}
		<!-- Counted and not drawn: the page's files were taken out, and the next are being read. -->
	{:else if searched}
		<Empty scope="page" icon="box" title={emptyWallSays('files', fileWords.asked, filtered, '')}>
			{clearWallSays(fileWords.asked, filtered)} to see the whole Collection.
		</Empty>
	{:else}
		<EmptyCollection {narrowed} />
	{/if}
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
		flex-direction: column;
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
</style>
