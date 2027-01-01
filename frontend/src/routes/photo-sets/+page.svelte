<script lang="ts">
	import { untrack } from 'svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
	import EntityCard from '$lib/components/entity/EntityCard.svelte';
	import EntityWallFlows from '$lib/components/entity/EntityWallFlows.svelte';
	import { WallVerbs } from '$lib/components/entity/wall-verbs.svelte';
	import { goto } from '$app/navigation';
	import EntityGrid from '$lib/components/entity/EntityGrid.svelte';
	import { WallLook } from '$lib/components/entity/wall-look.svelte';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { picturesSaid } from '$lib/entity/entity-counts';
	import { setCountSaid } from '$lib/entity/photo-set-count';
	import { cardCells } from '$lib/components/entity/entity-counts';
	import EntitySelectionBar from '$lib/components/entity/EntitySelectionBar.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { anchorIn, asked, forgetAnchor, rememberAnchor } from '$lib/grid/anchor';
	import { photoSetsSort } from './sort.svelte';
	import { menuVerbs } from '$lib/components/common/verbs';
	import { entityVerbs } from '$lib/components/entity/verbs';
	import { fetchOnto } from '$lib/library/aimed-drop.svelte';
	import { COLLECTION_ORDERS } from '$lib/library/collections.svelte';
	import { api } from '$lib/api/client';
	import { session } from '$lib/shell/session.svelte';
	import { announceDropped } from '$lib/library/bulk';
	import { addedFiles, staysPut } from '$lib/library/files-added';
	import { photoSets } from '$lib/library/photo-sets.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { page as address } from '$app/state';
	import { WallWords, emptyWallSays, wordsIn } from '$lib/components/shell/wall-words';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { facetParams } from '$lib/components/shell/facet-labels';
	import { dropTarget } from '$lib/components/common/drag-assign.svelte';
	import type { components } from '$lib/api/schema';

	type PhotoSet = Pick<
		components['schemas']['PhotoSetSummary'],
		| 'id'
		| 'name'
		| 'locked'
		| 'cover_asset_id'
		| 'cover_upload_id'
		| 'item_count'
		| 'origin'
		| 'origin_url'
		| 'vault'
		| 'favorite'
		| 'pinned'
		| 'rating'
		| 'shared'
		| 'restricted'
		| 'guests_off'
	> &
		Partial<
			Pick<
				components['schemas']['PhotoSetSummary'],
				'counts' | 'cover_at_ms' | 'cover_frame' | 'art' | 'filling' | 'size_bytes'
			>
		>;

	let items = $state<PhotoSet[]>([]);
	let total = $state(0);
	let loading = $state(true);
	let failed = $state<string | null>(null);
	let failure: unknown = $state(null);

	const paging = new CardPaging(24, 'wall.photo-sets');

	const order = $derived(photoSetsSort.value);

	const narrowedBy = $derived(facetParams('photo_set', address.url.searchParams));
	const narrowedKey = $derived(JSON.stringify(narrowedBy));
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
	const listKey = $derived(`${narrowedKey}\n${prefix}`);

	const selection = new Selection();
	const gesture = new TileGesture(selection, () =>
		items.filter((one) => !one.locked).map((one) => one.id)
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
		const here = items.map((one) => one.id);
		untrack(() => selection.retain(here));
	});

	const look = new WallLook('photo-sets', 'cards');

	const mine = Symbol('photo-sets-wall');

	$effect(() => {
		screenBar.publish(mine, {
			filterable: true,
			subject: 'photo_set',
			count: loading ? undefined : total,
			resizable: true,
			playable: "Photo Sets only contain pictures, so there's nothing to play",
			sorts: look.offered(COLLECTION_ORDERS),
			sort: order,
			onSort: (next) => {
				if (look.took(next)) return;
				photoSetsSort.set(next);
				paging.forget();
				paging.offset = 0;
				forgetAnchor(address.url, path);
			}
		});
	});

	$effect(() => () => screenBar.release(mine));

	const byId = (id: string) => items.find((one) => one.id === id);

	const path = address.url.pathname;

	let arriving = true;

	let askedFor = -1;
	let askedSize = -1;
	let askedOrder = '';
	let askedKey = '';

	async function load() {
		loading = true;
		failed = null;
		try {
			const page = await paging.fill(
				JSON.stringify([order, narrowedBy, prefix]),
				() => items,
				(ask) =>
					api.get<components['schemas']['PhotoSetList']>('/photo-sets', {
						query: { ...narrowedBy, prefix, anywhere: 'true', ...asked(ask), sort: order }
					}),
				(answer) => ({
					rows: answer.items ?? [],
					total: answer.total ?? 0,
					offset: answer.offset ?? 0
				})
			);
			if (page === null) return;
			items = page.rows;
			total = page.total;
			paging.land(page.offset);
			rememberAnchor(address.url, path, items[0]?.id, page.offset);
			loading = false;
		} catch (error) {
			[failed, failure] = ["Sift couldn't load the Photo Sets.", error];
			loading = false;
		}
	}

	$effect(() => {
		const wanted = paging.offset;
		const size = paging.size;
		const wantedOrder = order;
		const narrowing = listKey;
		const anchored = untrack(() => (arriving ? anchorIn(address.url) : null));
		arriving = false;
		untrack(() => {
			if (
				!anchored &&
				askedFor === wanted &&
				askedSize === size &&
				askedOrder === wantedOrder &&
				askedKey === narrowing
			)
				return;
			if (anchored) paging.arrive(anchored);
			askedFor = paging.offset;
			askedSize = size;
			askedOrder = wantedOrder;
			askedKey = narrowing;
			void load();
		});
	});

	let askedNarrowing = '';
	$effect(() => {
		const narrowing = listKey;
		untrack(() => {
			const first = askedNarrowing === '';
			askedNarrowing = narrowing;
			if (first) return;
			paging.forget();
			if (paging.offset !== 0) paging.offset = 0;
			forgetAnchor(address.url, path);
		});
	});

	reloadOnLibraryChange(load);

	const verbs = new WallVerbs({
		kind: () => 'photo_set',
		rows: () =>
			items.map((one) => ({
				id: one.id,
				name: one.name,
				count: one.item_count,
				favorite: one.favorite,
				hidden: one.vault,
				rating: one.rating,
				pinned: one.pinned
			})),
		changed: () => void load(),
		clear: () => selection.clear(),
		pins: true
	});

	function targetIds(id: string): string[] {
		return selection.has(id) ? selection.ordered(items.map((one) => one.id)) : [id];
	}

	const pickedIds = $derived(selection.ordered(items.map((one) => one.id)));

	function put(id: string, state: components['schemas']['PhotoSetStateView']) {
		items = items.map((one) => (one.id === id ? { ...one, ...state } : one));
	}

	async function heart(set: PhotoSet, wanted: boolean) {
		put(set.id, { favorite: wanted, rating: set.rating });
		try {
			const held = await api.put<components['schemas']['PhotoSetStateView']>(
				`/photo-sets/${set.id}/favorite`,
				{ body: { favorite: wanted } }
			);
			put(set.id, held);
		} catch (error) {
			put(set.id, { favorite: set.favorite, rating: set.rating });
			toasts.show("Sift couldn't save your favorite", { tone: 'error', failure: error });
		}
	}

	async function rate(set: PhotoSet, wanted: number | null) {
		put(set.id, { favorite: set.favorite, rating: wanted });
		try {
			const held = await api.put<components['schemas']['PhotoSetStateView']>(
				`/photo-sets/${set.id}/rating`,
				{ body: { rating: wanted } }
			);
			put(set.id, held);
		} catch (error) {
			put(set.id, { favorite: set.favorite, rating: set.rating });
			toasts.show("Sift couldn't save your rating", { tone: 'error', failure: error });
		}
	}

	async function addDropped(assetIds: string[], setId: string) {
		const set = byId(setId);
		const named = set ? thing('photo_set', setId, set.name) : 'that Photo Set';
		try {
			const done = await photoSets.add(setId, assetIds);
			const said = {
				added: ['Added ', addedFiles(done, picturesSaid), ' to ', named, staysPut(done)],
				already: ['Already in ', named]
			};
			announceDropped(done, assetIds.length, said, 'picture');
			await load();
		} catch (error) {
			toasts.show("Sift couldn't add those files", { tone: 'error', failure: error });
		}
	}
</script>

<svelte:head><title>Photo Sets</title></svelte:head>

<EntityGrid
	rows={look.rows}
	title="Photo Sets"
	icon="photo_library"
	drawn={items.length}
	{total}
	{loading}
	failed={failed ?? undefined}
	{failure}
	measure={paging.cards}
	page={paging.showing}
	empty={emptyWallSays(
		'Photo Sets',
		prefix,
		Object.keys(narrowedBy).length > 0,
		session.isAdmin
			? 'No Photo Sets yet. A Photo Set is a group of photos from one folder or download. To create one, choose Create a Photo Set on a folder.'
			: 'Nobody has shared a Photo Set with you yet.'
	)}
>
	{#snippet pager()}
		<Pager
			offset={paging.place}
			shown={items.length}
			{total}
			{loading}
			noun="Photo Sets"
			onfirst={() => paging.goTo(0, total)}
			onprevious={() => paging.step(-1, total)}
			onnext={() => paging.step(1, total)}
			onlast={() => paging.last(total)}
			onjump={(position) => paging.goTo(position - 1, total)}
		/>
	{/snippet}

	{#snippet controls()}
		<WallControls
			noun="Photo Set"
			plural="Photo Sets"
			bind:term
			onsettled={(typed) => words.write(address.url, typed)}
			onadd={session.isAdmin ? () => void goto('/photo-sets/new') : undefined}
		/>
	{/snippet}

	{#each items as set (set.id)}
		{@const target = dropTarget({
			kind: 'asset',
			targetId: set.id,
			onassign: addDropped,
			onlink: session.isAdmin
				? (url, id) => void fetchOnto(url, 'photo_set', id, set.name)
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
				href="/photo-sets/{set.id}"
				swapAs={{ kind: 'photo_set', id: set.id }}
				name={set.name}
				locked={set.locked}
				counts={cardCells('photo_set', set.id, `/photo-sets/${set.id}`, set.counts ?? {})}
				coverAssetId={set.cover_asset_id}
				coverUploadId={set.cover_upload_id}
				coverAtMs={set.cover_at_ms}
				coverFrame={set.cover_frame}
				art={set.art}
				detail={setCountSaid(set)}
				shared={set.shared}
				restricted={set.restricted}
				guests_off={set.guests_off}
				hidden={set.vault}
				onsharing={session.isAdmin ? () => verbs.askToShare([set.id]) : undefined}
				onhidden={() => verbs.askAboutHidden(set.id)}
				favorite={set.favorite}
				pinned={set.pinned}
				rating={set.rating}
				onfavorite={(next) => void heart(set, next)}
				onrate={(next) => void rate(set, next)}
				selected={selection.has(set.id)}
				id={set.id}
				onpressstart={(event) => gesture.pressStart(set.id, event)}
				onpressend={() => gesture.pressEnd()}
				onclickcapture={(event) => gesture.clicked(set.id, event)}
				dropping={target.over}
			>
				{#snippet menu()}
					<VerbMenuItems
						ids={targetIds(set.id)}
						subjectId={set.id}
						verbs={menuVerbs(
							entityVerbs({
								isAdmin: session.isAdmin,
								showingHidden: verbs.allHidden(targetIds(set.id)),
								pinned: verbs.allPinned(targetIds(set.id)),
								favorite: verbs.allFavorite(targetIds(set.id)),
								rating: verbs.sharedRating(targetIds(set.id)),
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
			order={() => items.map((one) => one.id)}
			noun="Photo Set"
			showingHidden={verbs.allHidden(pickedIds)}
			pinned={verbs.allPinned(pickedIds)}
			favorite={verbs.allFavorite(pickedIds)}
			rating={verbs.sharedRating(pickedIds)}
			handlers={verbs.handlers}
		/>
	{/snippet}
</EntityGrid>

<svelte:window onkeydown={letGo} />

<EntityWallFlows {verbs} />
