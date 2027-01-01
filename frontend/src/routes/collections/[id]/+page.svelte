<script lang="ts">
	import { filesSaid, sizeOf, withSize } from '$lib/entity/entity-counts';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import ShareDialog from '$lib/components/ShareDialog.svelte';
	import type { ShareTarget } from '$lib/library/sharing';
	import type { CoverMore, Frame } from '$lib/entity/cover-frame';
	import { untrack } from 'svelte';
	import { page } from '$app/state';
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageAbove from '$lib/components/shell/PageAbove.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import EntityHeader from '$lib/components/entity/EntityHeader.svelte';
	import HeaderSkeleton from '$lib/components/common/HeaderSkeleton.svelte';
	import HeaderLoading from '$lib/components/entity/HeaderLoading.svelte';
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
	import { announceDropped } from '$lib/library/bulk';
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

	const HISTORY = 'history';

	const asked = $derived(page.url.searchParams.get('show'));
	const showingHistory = $derived(asked === HISTORY);
	const shown = $derived<RelatedKind>(chosenTab('collection', asked));
	const showingFiles = $derived(shown === 'files' && !showingHistory);
	const fileWords = new TabWords();

	const counts = new TabCounts();
	$effect(() => counts.follow('collection', id));
	reloadOnLibraryChange(() => counts.refresh());

	let collection = $state<Collection | null>(null);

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
	let picked = $state<{ for: string; total: number } | null>(null);

	const filters = $derived(contentsAsked(page.url));
	const filtersKey = $derived(JSON.stringify(filters));
	const narrowing = $derived(narrowingOf(page.url));
	const narrowed = $derived(Object.keys(narrowing).length > 0);
	const searched = $derived(Object.keys(filters).some((name) => !(name in narrowing)));
	const filtered = $derived(Object.keys(filters).some((one) => one !== 'q' && !(one in narrowing)));
	const picksKey = $derived(`${id}\n${JSON.stringify(narrowing)}`);
	const pickedTotal = $derived(picked?.for === picksKey ? picked.total : null);
	let counted = $state<{ for: string; total: number } | null>(null);
	const found = $derived(showingFiles && counted?.for === id ? counted.total : null);
	const wholeFiles = $derived(
		(searched || found === null ? (narrowed ? pickedTotal : collection?.item_count) : found) ??
			undefined
	);

	const tabs = $derived([
		...tabsFor('collection', id, `/collections/${id}`, {
			...counts.current,
			files: wholeFiles
		}),
		{
			id: HISTORY,
			label: 'History',
			icon: 'history' as const,
			href: `/collections/${id}?show=${HISTORY}`,
			count: counts.current.history
		}
	]);
	let unread = $state<{ for: string; failure: unknown } | null>(null);
	const rowUnread = $derived(unread?.for === id);
	let missing = $state(false);
	let confirming = $state<GridItem[]>([]);
	let confirmOpen = $state(false);
	let confirmVault = $state(false);

	const UNREAD = "Sift couldn't load this Collection.";
	const ALREADY_COVER = 'This file is already the cover';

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
					{
						id: 'share',
						label: 'Edit sharing',
						icon: 'group' as const,
						run: () => (shareOpen = true)
					}
				]
	);
	let shareOpen = $state(false);
	const shareTarget = $derived<ShareTarget | null>(
		collection ? { type: 'collection', id: collection.id, label: collection.name } : null
	);

	$effect(() => {
		void filtersKey;
		void refresh(id);
	});

	reloadOnLibraryChange(() => refresh(id));

	let asking = 0;

	async function refresh(collectionId: string) {
		if (!collectionId) return;
		const ask = (asking += 1);
		const picks =
			narrowed && (searched || !showingFiles) ? { key: picksKey, asked: narrowing } : null;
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

	function keep(row: Collection) {
		if (here.about(row.id)) collection = row;
	}

	let pickingPicture = $state(false);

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
			toasts.show("Sift couldn't use that picture as the cover", { tone: 'error', failure: error });
		}
	}

	async function uploadCover(file: File) {
		keep(await collections.uploadCover(id, file));
		toasts.show('Cover set', { tone: 'success' });
	}

	let takeOff: ((ids: string[]) => void) | null = null;
	function askToRemoveFiles(files: GridItem[], gone: (ids: string[]) => void) {
		takeOff = gone;
		confirming = files;
		if (files.length > 0) confirmOpen = true;
	}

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
				? "Sift couldn't remove that file from this Collection"
				: "Sift couldn't remove some files from this Collection";
		try {
			const done = await collections.removeItems(
				one,
				taken.map((item) => item.id)
			);
			if (done.skipped === 0 && here.about(one)) takeOff?.(taken.map((item) => item.id));
			libraryChanges.changed();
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
			announceDropped(done, assetIds.length, {
				added: ['Added ', addedFiles(done), staysPut(done)],
				already: 'Already in this Collection'
			});
			libraryChanges.changed();
		} catch (error) {
			toasts.show("Sift couldn't add those files", { tone: 'error', failure: error });
		}
	}

	const removeCollection = () =>
		deleteFromPage('collection', collection, (one) => collections.remove(one), here);

	const hiddenAs = $derived({
		noun: 'Collection',
		stays: vault.unlocked,
		named: (one: string) => (collection ? thing('collection', one, collection.name) : undefined),
		set: (one: string, flag: boolean) => collections.setVault(one, flag)
	});

	async function conceal() {
		const one = id;
		const moved = await setHidden([one], true, hiddenAs);
		if (moved.length > 0 && here(one)) await leaveFor('/collections');
	}

	const chips = new CollectionTags();
	$effect(() => {
		const wanted = id;
		untrack(() => void chips.read(wanted));
	});

	async function heart(favorite: boolean) {
		try {
			const one = id;
			await collections.setFavorite(one, favorite);
			if (collection?.id === one) collection = { ...collection, favorite };
		} catch (error) {
			toasts.show("Sift couldn't save your favorite", { tone: 'error', failure: error });
		}
	}

	async function rate(rating: number | null) {
		try {
			const one = id;
			await collections.setRating(one, rating);
			if (collection?.id === one) collection = { ...collection, rating };
		} catch (error) {
			toasts.show("Sift couldn't save your rating", { tone: 'error', failure: error });
		}
	}

	const chipsForHeader = $derived(chips.held.map((tag) => ({ id: tag.id, name: tag.name })));

	function setTag(tagId: string, add: boolean) {
		const one = id;
		return chips.set(one, tagId, add, () => here.about(one));
	}

	async function reveal() {
		const one = id;
		const moved = await setHidden([one], false, hiddenAs);
		if (moved.length > 0 && here.about(one)) await refresh(one);
	}

	const wholeCount = $derived(
		narrowed || searched || found === null ? (collection?.item_count ?? found ?? 0) : found
	);
	const countKnown = $derived(collection !== null || found !== null);
	const wholeBytes = $derived(
		collection && wholeCount === collection.item_count ? sizeOf(collection) : null
	);

	const target = $derived(
		dropTarget({ kind: 'asset', targetId: id, onassign: session.isAdmin ? addDropped : undefined })
	);
	const crumbs = $derived<Crumb[]>([
		{ label: 'Collections', href: '/collections' },
		{ label: collection?.name ?? '' }
	]);
</script>

<svelte:head><title>Collection</title></svelte:head>

{#if collection}
	<EntityDropZone kind="collection" id={collection.id} name={collection.name} />
{/if}

{#snippet tabStrip()}
	{#if counts.answered}
		<EntityTabs
			tabs={tabsCarryingPicks(tabs, page.url)}
			current={showingHistory ? HISTORY : shown}
			label="What to show for {collection?.name ?? 'this Collection'}"
		/>
	{:else}
		<HeaderSkeleton look="tabs" />
	{/if}
	<PickedFilter />
{/snippet}

{#snippet identity()}
	{#if collection === null && !rowUnread}
		<HeaderLoading kind="collection" icon={iconOf('collection')} />
	{:else}{@render named()}{/if}
{/snippet}

{#snippet named()}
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
	<Empty scope="page" icon="box" title="Sift couldn't find that Collection">
		It may have been deleted.
	</Empty>
{:else if showingHistory}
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
			{#if tab === 'files'}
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

	{:else if searched}
		<Empty scope="page" icon="box" title={emptyWallSays('files', fileWords.asked, filtered, '')}>
			{clearWallSays(fileWords.asked, filtered)} to see the whole Collection.
		</Empty>
	{:else if phoneWidth.yes && !narrowed}
		<Empty scope="page" icon="box">This Collection is empty</Empty>
	{:else}
		<EmptyCollection {narrowed} />
	{/if}
{/snippet}

<ShareDialog bind:open={shareOpen} targets={shareTarget ? [shareTarget] : []} />

<ConfirmDialog
	bind:open={confirmVault}
	title={collection ? `Hide "${collection.name}"?` : 'Hide this Collection?'}
	consequence={"This hides the Collection and its files from every page, count and search in your library. To see them again, unlock Hidden with your PIN. This doesn't affect what other users can see."}
	confirmLabel="Hide"
	onconfirm={conceal}
/>

<RemoveFiles bind:open={confirmOpen} files={confirming} onconfirm={removeItem} />

<PickPicture
	bind:open={pickingPicture}
	name={collection?.name ?? 'this Collection'}
	query={{ collections: id }}
	current={collection?.cover_asset_id ?? null}
	onpick={makeCover}
	onupload={uploadCover}
/>

<style>
	.drop {
		display: flex;
		flex-direction: column;
		block-size: 100%;
		min-block-size: 0;
		position: relative;
	}

	.drop.dropping::after {
		content: '';
		position: absolute;
		inset: 0;
		z-index: var(--z-popover);
		border: 1px solid var(--sift-accent);
		border-radius: var(--radius-md);
		pointer-events: none;
	}
</style>
