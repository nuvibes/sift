<script lang="ts">
	import { goto } from '$app/navigation';
	import { refusedMark } from '$lib/swap/refused';
	import { HeldNewcomers, reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import LetterIndex from '$lib/components/entity/LetterIndex.svelte';
	import { firstOfLetter, isNameOrder } from '$lib/entity/first-of-letter';
	import { BETWEEN_CARDS } from '$lib/grid/joined-cards.svelte';
	import EntityCard from '$lib/components/entity/EntityCard.svelte';
	import EntityWallFlows from '$lib/components/entity/EntityWallFlows.svelte';
	import { WallVerbs } from '$lib/components/entity/wall-verbs.svelte';
	import EntityGrid from '$lib/components/entity/EntityGrid.svelte';
	import { WallLook } from '$lib/components/entity/wall-look.svelte';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { filesSized, sizeOf } from '$lib/entity/entity-counts';
	import { cardCells } from '$lib/components/entity/entity-counts';
	import EntitySelectionBar from '$lib/components/entity/EntitySelectionBar.svelte';
	import { page as address } from '$app/state';
	import { WallWords, emptyWallSays, wordsIn } from '$lib/components/shell/wall-words';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { facetParams } from '$lib/components/shell/facet-labels';
	import { untrack } from 'svelte';
	import { session } from '$lib/shell/session.svelte';
	import { dropTarget } from '$lib/components/common/drag-assign.svelte';
	import { TAGS_PER_PAGE, TAG_ORDERS, tags } from '$lib/entity/tags.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { anchorIn, forgetAnchor, rememberAnchor } from '$lib/grid/anchor';
	import { tagsSort } from './sort.svelte';
	import { menuVerbs } from '$lib/components/common/verbs';
	import { entityVerbs } from '$lib/components/entity/verbs';
	import { enrichBoxes, loadEnrichBoxes } from '$lib/entity/enrichment.svelte';
	import { fetchOnto } from '$lib/library/aimed-drop.svelte';
	import { announceDropped } from '$lib/library/bulk';
	import { addedFiles, staysPut } from '$lib/library/files-added';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';

	const order = $derived(tagsSort.value);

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

	let askedFor = -1;
	let askedSize = -1;
	let askedOrder = '';
	let askedNarrowing = '';
	let askedPrefix = '';
	let askedGrouped = false;

	const narrowedBy = $derived(facetParams('tag', address.url.searchParams));
	const narrowedKey = $derived(JSON.stringify(narrowedBy));

	const paging = new CardPaging(TAGS_PER_PAGE, 'wall.tags', true);
	paging.rested = (position) =>
		rememberAnchor(address.url, path, shown[position - paging.offset]?.id, position);

	const path = address.url.pathname;

	let arriving = true;

	const held = new HeldNewcomers<(typeof tags.items)[number]>();
	let fromBell = false;
	$effect(() => {
		const items = tags.items;
		untrack(() => held.take(items, fromBell, paging.joins));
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

	const look = new WallLook('tags', 'rows');

	const lettered = $derived(phoneWidth.yes && prefix === '' && isNameOrder(order) ? order : null);
	const grouped = $derived(look.rows && !isNameOrder(order) && !narrowedBy.category);

	async function jumpTo(letter: string) {
		if (lettered === null) return;
		try {
			const at = await firstOfLetter('/tags', narrowedBy, lettered, letter);
			paging.goTo(at ?? tags.total - 1, tags.total);
		} catch (error) {
			toasts.show("Sift couldn't load the Tags", { tone: 'error', failure: error });
		}
	}

	const mine = Symbol('tags-wall');

	$effect(() => {
		screenBar.publish(mine, {
			filterable: true,
			subject: 'tag',
			count: tags.loaded ? tags.total : undefined,
			resizable: true,
			playable: 'Open a Tag to play its files',
			sorts: look.offered(TAG_ORDERS),
			sort: order,
			onSort: (next) => {
				if (look.took(next)) return;
				tagsSort.set(next);
				paging.offset = 0;
				forgetAnchor(address.url, path);
			}
		});
	});

	$effect(() => () => screenBar.release(mine));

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

	$effect(() => {
		const wanted = paging.offset;
		const size = paging.size;
		const wantedOrder = order;
		const narrowing = narrowedKey;
		const wantedPrefix = prefix;
		const wantedGrouped = grouped;
		const stale = !tags.loaded;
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
				askedOrder === wantedOrder &&
				askedGrouped === wantedGrouped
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
			askedGrouped = wantedGrouped;
			void tags.fill(paging, wantedOrder, narrowedBy, wantedPrefix, wantedGrouped).then(() => {
				if (paging.joins) return;
				rememberAnchor(address.url, path, tags.items[0]?.id, paging.offset);
			});
		});
	});

	async function assignDropped(assetIds: string[], tagId: string) {
		const tag = tags.byId(tagId);
		const named = tag ? thing('tag', tagId, tag.name) : 'with that Tag';
		try {
			const done = await tags.assign(assetIds, [tagId]);
			announceDropped(done, assetIds.length, {
				added: ['Tagged ', addedFiles(done), ' ', named, staysPut(done)],
				already: ['Already tagged ', named]
			});
		} catch (error) {
			toasts.show("Sift couldn't tag those files", { tone: 'error', failure: error });
		}
	}

	async function heart(one: { id: string; name: string }, favorite: boolean) {
		try {
			await tags.setFavorite(one.id, favorite);
		} catch (error) {
			toasts.show("Sift couldn't save your favorite", { tone: 'error', failure: error });
		}
	}

	async function rate(one: { id: string; name: string }, rating: number | null) {
		try {
			await tags.setRating(one.id, rating);
		} catch (error) {
			toasts.show("Sift couldn't save your rating", { tone: 'error', failure: error });
		}
	}

	$effect(() => {
		if (session.isAdmin) loadEnrichBoxes();
	});

	function reread() {
		fromBell = true;
		void tags.fill(paging, order, undefined, prefix, grouped).finally(() => (fromBell = false));
	}

	const verbs = new WallVerbs({
		kind: () => 'tag',
		rows: () =>
			shown.map((one) => ({
				id: one.id,
				name: one.name,
				count: one.asset_count,
				favorite: one.favorite ?? false,
				hidden: one.hidden,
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

	const enrichment = verbs.enrichment('tag');

	reloadOnLibraryChange(reread);
</script>

<svelte:head><title>Tags</title></svelte:head>

<EntityGrid
	rows={look.rows}
	title="Tags"
	icon="shoppingmode"
	drawn={shown.length}
	total={tags.total}
	loading={tags.loading}
	failed={tags.failed ? "Sift couldn't load the Tags." : null}
	failure={tags.failure}
	measure={measureWall}
	joined={paging}
	noun="Tags"
	indexed={lettered !== null}
	page={paging.showing}
	empty={emptyWallSays(
		'Tags',
		prefix,
		Object.keys(narrowedBy).length > 0,
		session.isAdmin
			? 'No Tags yet. Select files in Browse, then add a Tag.'
			: 'Nobody has shared a Tag with you yet.'
	)}
>
	{#snippet pager()}
		<Pager
			{...paging.said(shown.length)}
			total={tags.total}
			loading={!tags.loaded}
			noun="Tags"
			onfirst={() => paging.goTo(0, tags.total)}
			onprevious={() => paging.step(-1, tags.total)}
			onnext={() => paging.step(1, tags.total)}
			onlast={() => paging.last(tags.total)}
			onjump={(position) => paging.goTo(position - 1, tags.total)}
		/>
	{/snippet}

	{#snippet controls()}
		<WallControls
			noun="Tag"
			plural="Tags"
			bind:term
			onsettled={(typed) => words.write(address.url, typed)}
			maxlength={64}
			onadd={session.isAdmin ? () => void goto('/tags/new') : undefined}
		/>
	{/snippet}

	{#each shown as tag, index (tag.id)}
		{#if tag.category_group && tag.category_group !== shown[index - 1]?.category_group}
			<div class="category" role="listitem" {...{ [BETWEEN_CARDS]: '' }}>
				<SectionHeading band level={2}>{tag.category_group}</SectionHeading>
			</div>
		{/if}
		{@const target = dropTarget({
			kind: 'asset',
			targetId: tag.id,
			onassign: assignDropped,
			onlink: session.isAdmin ? (url, id) => void fetchOnto(url, 'tag', id, tag.name) : undefined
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
				href="/tags/{tag.id}"
				swapAs={{ kind: 'tag', id: tag.id, refused: refusedMark(tag) }}
				name={tag.name}
				glyph={look.rows ? 'shoppingmode' : undefined}
				locked={tag.locked}
				counts={cardCells('tag', tag.id, `/tags/${tag.id}`, tag.counts)}
				coverAssetId={tag.cover_asset_id}
				coverUploadId={tag.cover_upload_id}
				coverAtMs={tag.cover_at_ms}
				coverFrame={tag.cover_frame}
				art={tag.art}
				detail={filesSized(tag.asset_count, sizeOf(tag))}
				shared={tag.shared}
				restricted={tag.restricted}
				guests_off={tag.guests_off}
				hidden={tag.hidden}
				onsharing={session.isAdmin ? () => verbs.askToShare([tag.id]) : undefined}
				onhidden={() => verbs.askAboutHidden(tag.id)}
				favorite={tag.favorite ?? false}
				pinned={tag.pinned ?? false}
				rating={tag.rating ?? null}
				onfavorite={(next) => void heart(tag, next)}
				onrate={(next) => void rate(tag, next)}
				dropping={target.over}
				selected={selection.has(tag.id)}
				id={tag.id}
				onpressstart={(event) => gesture.pressStart(tag.id, event)}
				onpressend={() => gesture.pressEnd()}
				onclickcapture={(event) => gesture.clicked(tag.id, event)}
			>
				{#snippet menu()}
					<VerbMenuItems
						ids={targetIds(tag.id)}
						subjectId={tag.id}
						verbs={menuVerbs(
							entityVerbs({
								isAdmin: session.isAdmin,
								count: targetIds(tag.id).length,
								showingHidden: verbs.allHidden(targetIds(tag.id)),
								pinned: verbs.allPinned(targetIds(tag.id)),
								favorite: verbs.allFavorite(targetIds(tag.id)),
								rating: verbs.sharedRating(targetIds(tag.id)),
								handlers: verbs.handlers,
								keptLocal: enrichment.allKeptLocal(targetIds(tag.id)),
								keptFromSwaps: verbs.keptFromSwaps(targetIds(tag.id)),
								enrichRefused: enrichment.anyRefused(targetIds(tag.id)),
								...(enrichment.why(targetIds(tag.id))
									? { enrichWhy: enrichment.why(targetIds(tag.id)) as string }
									: {}),
								enrichBoxes: enrichBoxes()
							})
						)}
					/>
				{/snippet}
			</EntityCard>
		</div>
	{/each}
	{#snippet floating()}
		{#if lettered !== null && tags.total > 0}
			<LetterIndex backwards={lettered === 'name_za'} onjump={(letter) => void jumpTo(letter)} />
		{/if}
		<EntitySelectionBar
			{selection}
			order={() => shown.map((one) => one.id)}
			noun="Tag"
			showingHidden={verbs.allHidden(pickedIds)}
			pinned={verbs.allPinned(pickedIds)}
			favorite={verbs.allFavorite(pickedIds)}
			rating={verbs.sharedRating(pickedIds)}
			handlers={verbs.handlers}
			enrichBoxes={enrichBoxes()}
		/>
	{/snippet}
</EntityGrid>

<svelte:window onkeydown={letGo} />

<EntityWallFlows {verbs} />

<style>
	.category {
		padding-block: var(--space-4) var(--space-1);
	}
</style>
