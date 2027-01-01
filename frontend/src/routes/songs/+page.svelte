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
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { filesSized, sizeOf } from '$lib/entity/entity-counts';
	import { cardCells } from '$lib/components/entity/entity-counts';
	import EntitySelectionBar from '$lib/components/entity/EntitySelectionBar.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { anchorIn, asked, forgetAnchor, rememberAnchor } from '$lib/grid/anchor';
	import { SONG_ORDERS, songsSort } from './sort.svelte';
	import SongArtists from '$lib/components/entity/SongArtists.svelte';
	import ArtistRenameDialog from '$lib/components/entity/ArtistRenameDialog.svelte';
	import RowMenu from '$lib/components/common/RowMenu.svelte';
	import { ARTIST_FIELD, artistVerbs } from '$lib/entity/artists.svelte';
	import { menuVerbs } from '$lib/components/common/verbs';
	import { entityVerbs } from '$lib/components/entity/verbs';
	import { api } from '$lib/api/client';
	import { session } from '$lib/shell/session.svelte';
	import { announceDropped } from '$lib/library/bulk';
	import { addedFiles, staysPut } from '$lib/library/files-added';
	import { songs } from '$lib/entity/songs.svelte';
	import { iconOf } from '$lib/entity/related.svelte';
	import { drawnBy, glyphOf } from '$lib/entity/entity-picture';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { page as address } from '$app/state';
	import { WallWords, emptyWallSays, wordsIn } from '$lib/components/shell/wall-words';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { facetParams, rememberFacetNames } from '$lib/components/shell/facet-labels';
	import { dropTarget } from '$lib/components/common/drag-assign.svelte';
	import { fetchOnto } from '$lib/library/aimed-drop.svelte';
	import type { components } from '$lib/api/schema';

	type Song = Pick<
		components['schemas']['SongSummary'],
		'id' | 'name' | 'locked' | 'cover_asset_id' | 'cover_upload_id' | 'item_count'
	> &
		Partial<
			Pick<
				components['schemas']['SongSummary'],
				| 'favorite'
				| 'pinned'
				| 'rating'
				| 'counts'
				| 'size_bytes'
				| 'cover_at_ms'
				| 'cover_frame'
				| 'art'
				| 'artists'
				| 'vault'
			>
		>;

	const MUSIC = iconOf('song');

	let items = $state<Song[]>([]);
	let total = $state(0);
	let loading = $state(true);
	let failed = $state<string | null>(null);
	let failure: unknown = $state(null);

	const paging = new CardPaging(24, 'wall.songs');

	const order = $derived(songsSort.value);

	const narrowedBy = $derived(facetParams('song', address.url.searchParams));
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

	const mine = Symbol('songs-wall');

	$effect(() => {
		screenBar.publish(mine, {
			filterable: true,
			subject: 'song',
			count: loading ? undefined : total,
			chipVerbs: (field, value, label) =>
				field === ARTIST_FIELD && !value.startsWith('-')
					? artistVerbs({ id: value, name: label }, session.isAdmin)
					: [],
			resizable: true,
			playable: 'Open a Song to play its files',
			sorts: [...SONG_ORDERS],
			sort: order,
			onSort: (next) => {
				songsSort.set(next);
				paging.forget();
				paging.offset = 0;
				forgetAnchor(address.url, path);
			}
		});
	});

	$effect(() => () => screenBar.release(mine));

	const byId = (id: string) => items.find((one) => one.id === id);

	const oneArtist = $derived.by(() => {
		const asked = address.url.searchParams.getAll(ARTIST_FIELD);
		if (asked.length !== 1 || asked[0].startsWith('-')) return null;
		for (const song of items) {
			const found = (song.artists ?? []).find((one) => one.id === asked[0]);
			if (found) return found;
		}
		return null;
	});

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
					api.get<components['schemas']['SongList']>('/songs', {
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
			rememberFacetNames(
				'artists',
				items.flatMap((one) =>
					(one.artists ?? []).map((artist) => ({
						value: artist.id,
						label: artist.name,
						count: 0
					}))
				)
			);
			paging.land(page.offset);
			rememberAnchor(address.url, path, items[0]?.id, page.offset);
			loading = false;
		} catch (error) {
			[failed, failure] = ["Sift couldn't load the Songs.", error];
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
		kind: () => 'song',
		rows: () =>
			items.map((one) => ({
				id: one.id,
				name: one.name,
				count: one.item_count,
				favorite: one.favorite,
				rating: one.rating,
				pinned: one.pinned,
				hidden: one.vault,
				picture: drawnBy('song', one)
			})),
		changed: () => void load(),
		clear: () => selection.clear(),
		pins: true
	});

	function targetIds(id: string): string[] {
		return selection.has(id) ? selection.ordered(items.map((one) => one.id)) : [id];
	}

	const pickedIds = $derived(selection.ordered(items.map((one) => one.id)));

	function put(id: string, state: components['schemas']['SongStateView']) {
		items = items.map((one) => (one.id === id ? { ...one, ...state } : one));
	}

	async function heart(song: Song, wanted: boolean) {
		put(song.id, { favorite: wanted, rating: song.rating ?? null });
		try {
			const held = await api.put<components['schemas']['SongStateView']>(
				`/songs/${song.id}/favorite`,
				{ body: { favorite: wanted } }
			);
			put(song.id, held);
		} catch (error) {
			put(song.id, { favorite: song.favorite ?? false, rating: song.rating ?? null });
			toasts.show("Sift couldn't save your favorite", { tone: 'error', failure: error });
		}
	}

	async function rate(song: Song, wanted: number | null) {
		put(song.id, { favorite: song.favorite ?? false, rating: wanted });
		try {
			const held = await api.put<components['schemas']['SongStateView']>(
				`/songs/${song.id}/rating`,
				{ body: { rating: wanted } }
			);
			put(song.id, held);
		} catch (error) {
			put(song.id, { favorite: song.favorite ?? false, rating: song.rating ?? null });
			toasts.show("Sift couldn't save your rating", { tone: 'error', failure: error });
		}
	}

	async function addDropped(assetIds: string[], songId: string) {
		const song = byId(songId);
		const named = song ? thing('song', songId, song.name) : 'that Song';
		try {
			const done = await songs.add(songId, assetIds);
			announceDropped(done, assetIds.length, {
				added: ['Added ', addedFiles(done), ' to ', named, staysPut(done)],
				already: ['Already on ', named]
			});
			await load();
		} catch (error) {
			toasts.show("Sift couldn't add those files", { tone: 'error', failure: error });
		}
	}
</script>

<svelte:head><title>Music</title></svelte:head>

<EntityGrid
	title="Music"
	icon={MUSIC}
	drawn={items.length}
	{total}
	{loading}
	failed={failed ?? undefined}
	{failure}
	measure={paging.cards}
	cardHolds="line"
	page={paging.showing}
	empty={emptyWallSays(
		'Songs',
		prefix,
		Object.keys(narrowedBy).length > 0,
		session.isAdmin
			? "No Songs yet. Sift adds Songs using music recognition or a download's page, or you can add one yourself."
			: 'None of your files have a Song yet.'
	)}
>
	{#snippet pager()}
		<Pager
			offset={paging.place}
			shown={items.length}
			{total}
			{loading}
			noun="Songs"
			onfirst={() => paging.goTo(0, total)}
			onprevious={() => paging.step(-1, total)}
			onnext={() => paging.step(1, total)}
			onlast={() => paging.last(total)}
			onjump={(position) => paging.goTo(position - 1, total)}
		/>
	{/snippet}

	{#snippet controls()}
		{#if oneArtist && artistVerbs(oneArtist, session.isAdmin).length > 0}
			<RowMenu
				verbs={artistVerbs(oneArtist, session.isAdmin)}
				ids={[oneArtist.id]}
				label="Options for {oneArtist.name}"
				words={oneArtist.name}
			/>
		{/if}
		<WallControls
			noun="Song"
			plural="Songs"
			bind:term
			onsettled={(typed) => words.write(address.url, typed)}
			onadd={session.isAdmin ? () => void goto('/songs/new') : undefined}
		/>
	{/snippet}

	{#each items as song (song.id)}
		{@const target = dropTarget({
			kind: 'asset',
			targetId: song.id,
			onassign: addDropped,
			onlink: session.isAdmin ? (url, id) => void fetchOnto(url, 'song', id, song.name) : undefined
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
				href="/songs/{song.id}"
				swapAs={{ kind: 'song', id: song.id }}
				name={song.name}
				locked={song.locked}
				counts={cardCells('song', song.id, `/songs/${song.id}`, song.counts ?? {})}
				coverAssetId={song.cover_asset_id}
				coverUploadId={song.cover_upload_id}
				coverAtMs={song.cover_at_ms}
				coverFrame={song.cover_frame}
				art={song.art}
				glyph={glyphOf('song')}
				detail={filesSized(song.item_count, sizeOf(song))}
				hidden={song.vault}
				onhidden={() => verbs.askAboutHidden(song.id)}
				favorite={song.favorite ?? false}
				pinned={song.pinned ?? false}
				rating={song.rating ?? null}
				onfavorite={(next) => void heart(song, next)}
				onrate={(next) => void rate(song, next)}
				selected={selection.has(song.id)}
				id={song.id}
				onpressstart={(event) => gesture.pressStart(song.id, event)}
				onpressend={() => gesture.pressEnd()}
				onclickcapture={(event) => gesture.clicked(song.id, event)}
				dropping={target.over}
			>
				{#snippet byline()}
					<SongArtists artists={song.artists ?? []} />
				{/snippet}
				{#snippet menu()}
					<VerbMenuItems
						ids={targetIds(song.id)}
						subjectId={song.id}
						verbs={menuVerbs(
							entityVerbs({
								isAdmin: session.isAdmin,
								showingHidden: verbs.allHidden(targetIds(song.id)),
								pinned: verbs.allPinned(targetIds(song.id)),
								favorite: verbs.allFavorite(targetIds(song.id)),
								rating: verbs.sharedRating(targetIds(song.id)),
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
			noun="Song"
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
<ArtistRenameDialog />
