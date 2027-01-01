<script lang="ts">
	import { HeldNewcomers, reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
	import EntityCard from '$lib/components/entity/EntityCard.svelte';
	import EntityWallFlows from '$lib/components/entity/EntityWallFlows.svelte';
	import { WallVerbs } from '$lib/components/entity/wall-verbs.svelte';
	import EntityGrid from '$lib/components/entity/EntityGrid.svelte';
	import { WallLook } from '$lib/components/entity/wall-look.svelte';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { filesSized, sizeOf } from '$lib/entity/entity-counts';
	import { cardCells } from '$lib/components/entity/entity-counts';
	import EntitySelectionBar from '$lib/components/entity/EntitySelectionBar.svelte';
	import { untrack } from 'svelte';
	import { session } from '$lib/shell/session.svelte';
	import { goto } from '$app/navigation';
	import { page as address } from '$app/state';
	import { WallWords, emptyWallSays, wordsIn } from '$lib/components/shell/wall-words';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { facetParams } from '$lib/components/shell/facet-labels';
	import { dropTarget } from '$lib/components/common/drag-assign.svelte';
	import {
		COLLECTIONS_PER_PAGE,
		COLLECTION_ORDERS,
		collections
	} from '$lib/library/collections.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { anchorIn, forgetAnchor, rememberAnchor } from '$lib/grid/anchor';
	import { collectionsSort } from './sort.svelte';
	import { menuVerbs } from '$lib/components/common/verbs';
	import { entityVerbs } from '$lib/components/entity/verbs';
	import { fetchOnto } from '$lib/library/aimed-drop.svelte';
	import { announceDropped } from '$lib/library/bulk';
	import { addedFiles, staysPut } from '$lib/library/files-added';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';

	const selection = new Selection();
	const gesture = new TileGesture(selection, () =>
		shown.filter((one) => !one.locked).map((one) => one.id)
	);

	function letGo(event: KeyboardEvent) {
		if (gesture.undoKeys(event)) {
			event.preventDefault();
			event.stopPropagation();
			return;
		}
		if (event.key === 'Escape' && gesture.escaped(event)) event.stopPropagation();
	}

	$effect(() => {
		const here = new Set(shown.map((one) => one.id));
		untrack(() => selection.retain([...here]));
	});

	const order = $derived(collectionsSort.value);

	let askedFor = -1;
	let askedSize = -1;
	let askedOrder = '';
	let term = $state('');
	const prefix = $derived(wordsIn(address.url));
	const words = new WallWords();

	$effect(() => {
		const arrived = prefix;
		untrack(() => {
			if (words.echoed(arrived)) return;
			term = arrived;
		});
	});

	let askedNarrowing = '';
	let askedPrefix = '';

	const narrowedBy = $derived(facetParams('collection', address.url.searchParams));
	const narrowedKey = $derived(JSON.stringify(narrowedBy));

	const paging = new CardPaging(COLLECTIONS_PER_PAGE, 'wall.collections');

	const path = address.url.pathname;

	let arriving = true;

	const held = new HeldNewcomers<(typeof collections.items)[number]>();
	let fromBell = false;
	$effect(() => {
		const items = collections.items;
		untrack(() => held.take(items, fromBell));
	});
	const shown = $derived(held.shown);
	function measureWall(wall: HTMLElement): () => void {
		const stop = held.watch(wall);
		const measured = paging.cards(wall);
		return () => {
			stop();
			measured();
		};
	}

	const look = new WallLook('collections', 'cards');

	const mine = Symbol('collections-wall');

	$effect(() => {
		screenBar.publish(mine, {
			filterable: true,
			subject: 'collection',
			count: collections.loaded ? collections.total : undefined,
			resizable: true,
			playable: 'Open a Collection to play its files',
			sorts: look.offered(COLLECTION_ORDERS),
			sort: order,
			onSort: (next) => {
				if (look.took(next)) return;
				collectionsSort.set(next);
				paging.offset = 0;
				forgetAnchor(address.url, path);
			}
		});
	});

	$effect(() => () => screenBar.release(mine));

	$effect(() => {
		const wanted = paging.offset;
		const size = paging.size;
		const wantedOrder = order;
		const narrowing = narrowedKey;
		const wantedPrefix = prefix;
		const stale = !collections.loaded;
		untrack(() => {
			if (arriving) {
				arriving = false;
				paging.arrive(anchorIn(address.url));
			}
			const narrowed = askedNarrowing !== narrowing || askedPrefix !== wantedPrefix;
			if (
				!stale &&
				!narrowed &&
				askedFor === wanted &&
				askedSize === size &&
				askedOrder === wantedOrder
			) {
				return;
			}
			const moved = narrowed && askedNarrowing !== '';
			const at = moved ? 0 : wanted;
			if (paging.offset !== at) paging.offset = at;
			if (moved) {
				paging.forget();
				forgetAnchor(address.url, path);
			}
			askedFor = at;
			askedSize = size;
			askedOrder = wantedOrder;
			askedNarrowing = narrowing;
			askedPrefix = wantedPrefix;
			void collections
				.fill(paging, wantedOrder, narrowedBy, wantedPrefix)
				.then(() => rememberAnchor(address.url, path, collections.items[0]?.id, paging.offset));
		});
	});

	async function addDropped(assetIds: string[], collectionId: string) {
		const collection = collections.byId(collectionId);
		const named = collection
			? thing('collection', collectionId, collection.name)
			: 'that Collection';
		try {
			const done = await collections.add(collectionId, assetIds);
			announceDropped(done, assetIds.length, {
				added: ['Added ', addedFiles(done), ' to ', named, staysPut(done)],
				already: ['Already in ', named]
			});
		} catch (error) {
			toasts.show("Sift couldn't add those files", { tone: 'error', failure: error });
		}
	}

	async function heart(one: { id: string; name: string }, favorite: boolean) {
		try {
			await collections.setFavorite(one.id, favorite);
		} catch (error) {
			toasts.show("Sift couldn't save your favorite", { tone: 'error', failure: error });
		}
	}

	async function rate(one: { id: string; name: string }, rating: number | null) {
		try {
			await collections.setRating(one.id, rating);
		} catch (error) {
			toasts.show("Sift couldn't save your rating", { tone: 'error', failure: error });
		}
	}

	function reread() {
		fromBell = true;
		void collections.fill(paging, order, undefined, prefix).finally(() => (fromBell = false));
	}

	const verbs = new WallVerbs({
		kind: () => 'collection',
		rows: () =>
			shown.map((one) => ({
				id: one.id,
				name: one.name,
				count: one.item_count,
				favorite: one.favorite ?? false,
				hidden: one.vault,
				rating: one.rating ?? null,
				pinned: one.pinned ?? false
			})),
		changed: () => reread(),
		clear: () => selection.clear(),
		pins: true
	});

	function targetIds(id: string): string[] {
		return selection.has(id) ? selection.ordered(shown.map((one) => one.id)) : [id];
	}

	const pickedIds = $derived(selection.ordered(shown.map((one) => one.id)));

	reloadOnLibraryChange(reread);
</script>

<svelte:head><title>Collections</title></svelte:head>

<EntityGrid
	rows={look.rows}
	title="Collections"
	icon="box"
	drawn={shown.length}
	total={collections.total}
	loading={collections.loading}
	measure={measureWall}
	page={paging.showing}
	failed={collections.failed ? "Sift couldn't load the Collections." : null}
	failure={collections.failure}
	empty={emptyWallSays(
		'Collections',
		prefix,
		Object.keys(narrowedBy).length > 0,
		session.isAdmin
			? 'No Collections yet. A Collection is a list of files in any order you want.'
			: 'Nobody has shared a Collection with you yet.'
	)}
>
	{#snippet pager()}
		<Pager
			offset={paging.place}
			shown={shown.length}
			total={collections.total}
			loading={!collections.loaded}
			noun="Collections"
			onfirst={() => paging.goTo(0, collections.total)}
			onprevious={() => paging.step(-1, collections.total)}
			onnext={() => paging.step(1, collections.total)}
			onlast={() => paging.last(collections.total)}
			onjump={(position) => paging.goTo(position - 1, collections.total)}
		/>
	{/snippet}

	{#snippet controls()}
		<WallControls
			noun="Collection"
			plural="Collections"
			bind:term
			onsettled={(typed) => words.write(address.url, typed)}
			onadd={() => void goto('/collections/new')}
		/>
	{/snippet}

	{#each shown as collection (collection.id)}
		{@const target = dropTarget({
			kind: 'asset',
			targetId: collection.id,
			onassign: addDropped,
			onlink: session.isAdmin
				? (url, id) => void fetchOnto(url, 'collection', id, collection.name)
				: undefined
		})}
		<div
			role="listitem"
			data-drop-zone={target.zone}
			ondragenter={target.handlers.ondragenter}
			ondragover={target.handlers.ondragover}
			ondragleave={target.handlers.ondragleave}
			ondrop={target.handlers.ondrop}
		>
			<EntityCard
				row={look.rows}
				href="/collections/{collection.id}"
				swapAs={{ kind: 'collection', id: collection.id }}
				name={collection.name}
				locked={collection.locked}
				counts={cardCells(
					'collection',
					collection.id,
					`/collections/${collection.id}`,
					collection.counts
				)}
				coverAssetId={collection.cover_asset_id}
				coverUploadId={collection.cover_upload_id}
				coverAtMs={collection.cover_at_ms}
				coverFrame={collection.cover_frame}
				art={collection.art}
				detail={collection.guest_owner
					? `${collection.guest_owner}: ${filesSized(collection.item_count, sizeOf(collection))}`
					: filesSized(collection.item_count, sizeOf(collection))}
				shared={collection.shared}
				restricted={collection.restricted}
				guests_off={collection.guests_off}
				hidden={collection.vault}
				onsharing={session.isAdmin ? () => verbs.askToShare([collection.id]) : undefined}
				onhidden={() => verbs.askAboutHidden(collection.id)}
				favorite={collection.favorite ?? false}
				pinned={collection.pinned ?? false}
				rating={collection.rating ?? null}
				onfavorite={(next) => void heart(collection, next)}
				onrate={(next) => void rate(collection, next)}
				dropping={target.over}
				selected={selection.has(collection.id)}
				id={collection.id}
				onpressstart={(event) => gesture.pressStart(collection.id, event)}
				onpressend={() => gesture.pressEnd()}
				onclickcapture={(event) => gesture.clicked(collection.id, event)}
			>
				{#snippet menu()}
					<VerbMenuItems
						ids={targetIds(collection.id)}
						subjectId={collection.id}
						verbs={menuVerbs(
							entityVerbs({
								isAdmin: session.isAdmin,
								editable: targetIds(collection.id).every(
									(id) => shown.find((one) => one.id === id)?.editable === true
								),
								count: targetIds(collection.id).length,
								showingHidden: verbs.allHidden(targetIds(collection.id)),
								pinned: verbs.allPinned(targetIds(collection.id)),
								favorite: verbs.allFavorite(targetIds(collection.id)),
								rating: verbs.sharedRating(targetIds(collection.id)),
								handlers: verbs.handlers
							})
						)}
					/>
				{/snippet}
			</EntityCard>
		</div>
	{/each}
	{#snippet floating()}
		<EntitySelectionBar
			{selection}
			order={() => shown.map((one) => one.id)}
			noun="Collection"
			showingHidden={verbs.allHidden(pickedIds)}
			pinned={verbs.allPinned(pickedIds)}
			favorite={verbs.allFavorite(pickedIds)}
			rating={verbs.sharedRating(pickedIds)}
			editable={pickedIds.every((id) => shown.find((one) => one.id === id)?.editable === true)}
			handlers={verbs.handlers}
		/>
	{/snippet}
</EntityGrid>

<svelte:window onkeydown={letGo} />

<EntityWallFlows {verbs} />
