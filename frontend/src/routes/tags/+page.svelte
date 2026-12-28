<script lang="ts">
	import { goto } from '$app/navigation';
	import { refusedMark } from '$lib/swap/refused';
	import { HeldNewcomers, reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { Button } from '$lib/components/common';
	/* The tag screen: every tag, what it holds, and the editing of it. */
	import { SectionHeading, Selection, TileGesture, VerbMenuItems } from '$lib/components/common';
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
	import { announceSkipped } from '$lib/library/bulk';
	import { addedFiles, staysPut } from '$lib/library/files-added';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';

	/* What order the wall is in, and which page of it is showing. */
	/* Held in `./sort.svelte` and not here, because opening a row unmounts this screen. */
	const order = $derived(tagsSort.value);

	/* Which page, at what size, in what order was last asked for, so a settled screen does not
	   ask for the same thing twice. */
	/* What has been typed into the search box, and what the wall was last asked for. */
	let term = $state('');
	/* The words the wall is searched by live in its address, so the chip on the bar, Back and a
	   link all say the same thing as the box. */
	const prefix = $derived(wordsIn(address.url));
	const words = new WallWords();

	/* Words that reach the address any other way (the chip's cross, Back, the search band's See
	   all) are put in the box; the box's own write is not handed back to somebody still typing. */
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
	/** ...and under which filter, so a facet going on or off re-asks from the same place. */
	let askedNarrowing = '';
	/** ...and under which search, so a letter typed re-asks from the first page. */
	let askedPrefix = '';
	/** ...and whether it was grouped, which is another order. */
	let askedGrouped = false;

	/* What the bar has filtered this wall to, out of the address: only this noun's facets, never
	   the order or the page position. */
	const narrowedBy = $derived(facetParams('tag', address.url.searchParams));
	const narrowedKey = $derived(JSON.stringify(narrowedBy));

	/* Whole rows of the window, the same way every other wall pages (see `CardPaging`). */
	const paging = new CardPaging(TAGS_PER_PAGE, 'wall.tags', true);
	paging.rested = (position) =>
		rememberAnchor(address.url, path, shown[position - paging.offset]?.id, position);

	/* The route this wall belongs to, captured once, so a page landing under a row somebody has
	   just opened can be told from one landing on the wall itself. */
	const path = address.url.pathname;

	/* True exactly once: the first settle, which is somebody arriving at a link. */
	let arriving = true;

	/* What a bell brings while somebody is reading further down is held, so nothing they are
	   reading moves; at the top it comes straight in and the rows below slide. */
	const held = new HeldNewcomers<(typeof tags.items)[number]>();
	let fromBell = false;
	$effect(() => {
		const items = tags.items;
		untrack(() => held.take(items, fromBell, paging.joins));
	});
	const shown = $derived(held.shown);
	/* One function for the life of the screen: a new one each render would re-attach the wall. */
	function measureWall(wall: HTMLElement): () => void {
		const stop = held.watch(wall);
		const measured = paging.cards(wall);
		return () => {
			stop();
			measured();
		};
	}

	/* Rows or cards, on a phone. */
	const look = new WallLook('tags', 'rows');

	/* In name order the letters down the edge find a tag; in any other a phone's rows are grouped by
	   category, unless they are filtered to one. */
	const lettered = $derived(phoneWidth.yes && prefix === '' && isNameOrder(order) ? order : null);
	const grouped = $derived(look.rows && !isNameOrder(order) && !narrowedBy.category);

	async function jumpTo(letter: string) {
		if (lettered === null) return;
		try {
			const at = await firstOfLetter('/tags', narrowedBy, lettered, letter);
			paging.goTo(at ?? tags.total - 1, tags.total);
		} catch (error) {
			toasts.show("The tags couldn't be loaded.", { tone: 'error', failure: error });
		}
	}

	/* What this wall offers the bar above it. */
	const mine = Symbol('tags-wall');

	$effect(() => {
		screenBar.publish(mine, {
			filterable: true,
			subject: 'tag',
			count: tags.loaded ? tags.total : undefined,
			resizable: true,
			playable: 'Open a tag to play its files',
			sorts: look.offered(TAG_ORDERS),
			sort: order,
			onSort: (next) => {
				if (look.took(next)) return;
				tagsSort.set(next);
				/* A new order is a new list, so the page it was on means nothing in it, and
				   neither does the anchor in the address, which names a row of the list that has
				   just been replaced. */
				paging.offset = 0;
				forgetAnchor(address.url, path);
			}
		});
	});

	$effect(() => () => screenBar.release(mine));

	/* Picking several together, the same gesture and the same bar as every other wall. */
	const selection = new Selection();
	const gesture = new TileGesture(selection, () =>
		shown.filter((one) => !one.locked).map((one) => one.id)
	);

	function letGo(event: KeyboardEvent) {
		// Ctrl+Z takes back the last thing PICKED, Ctrl+Shift+Z picks it again.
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
		/* `loaded` is READ here and `loading` is not, and the split is the whole of it. */
		/* Named so the effect re-runs when the page moves or the order changes, which is the
		   whole point of it. */
		const wanted = paging.offset;
		const size = paging.size;
		const wantedOrder = order;
		const narrowing = narrowedKey;
		// The search is read here rather than inside the untracked block, for the same reason the
		// page and the order are: a letter typed is a different list and has to wake this.
		const wantedPrefix = prefix;
		const wantedGrouped = grouped;
		const stale = !tags.loaded;
		// UNTRACKED, and that is load-bearing. Reading the address inside an effect makes the effect
		// depend on it, and this effect's own answer WRITES the address, so it would re-run itself.
		untrack(() => {
			if (arriving) {
				arriving = false;
				// The anchor lives on the paging until the page lands (see `CardPaging.land`).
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
			/* A different filter is a different list, so the page it was on means nothing in it. */
			const moved = narrowed && askedNarrowing !== '';
			const at = moved ? 0 : wanted;
			if (paging.offset !== at) paging.offset = at;
			/* ...and the stale anchor comes OUT of the address with it, or a link copied from
			   the bar would carry a position belonging to a question nobody is asking any more. */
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
			void tags
				.fill(paging, wantedOrder, narrowedBy, wantedPrefix, wantedGrouped)
				// Written after the page lands, because turning to an anchor knows the offset it is
				// going to only once the answer arrives.
				.then(() => {
					if (paging.joins) return;
					rememberAnchor(address.url, path, tags.items[0]?.id, paging.offset);
				});
		});
	});

	async function assignDropped(assetIds: string[], tagId: string) {
		const tag = tags.byId(tagId);
		const named = tag ? thing('tag', tagId, tag.name) : 'with that tag';
		try {
			const done = await tags.assign(assetIds, [tagId]);
			toasts.show(
				done.changed === 0
					? ['Already tagged ', named]
					: ['Tagged ', addedFiles(done), ' ', named, staysPut(done)],
				{ tone: 'success' }
			);
			announceSkipped(done);
		} catch (error) {
			toasts.show("Those files couldn't be tagged", { tone: 'error', failure: error });
		}
	}

	/* The heart and the stars, which are THIS account's and reach nobody else's screen. */
	async function heart(one: { id: string; name: string }, favorite: boolean) {
		try {
			await tags.setFavorite(one.id, favorite);
		} catch (error) {
			toasts.show("Your favorite couldn't be saved", { tone: 'error', failure: error });
		}
	}

	async function rate(one: { id: string; name: string }, rating: number | null) {
		try {
			await tags.setRating(one.id, rating);
		} catch (error) {
			toasts.show("Your rating couldn't be saved", { tone: 'error', failure: error });
		}
	}

	/* Every verb this wall offers, for the bar AND for each card's menu, from the one registry. */
	$effect(() => {
		if (session.isAdmin) loadEnrichBoxes();
	});

	/* Read the wall again, at the page, the order and the search it is showing. */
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
		/* A pin moves the row to the top of this very list, so this wall offers it. */
		pins: true
	});

	/* What a right-click acts on: the selection when this row is part of one, this row alone
	   otherwise: the same rule the file grid follows. */
	function targetIds(id: string): string[] {
		return selection.has(id) ? selection.ordered(shown.map((one) => one.id)) : [id];
	}

	const pickedIds = $derived(selection.ordered(shown.map((one) => one.id)));

	/* Where the Enrich rows stand for these, read off the holder the registry's handlers refuse
	   from, so the row pressed and the row greyed out cannot disagree. */
	const enrichment = verbs.enrichment('tag');

	/* And again whenever a share or a restrict moves, because this list is scoped: what belongs
	   in it changes without anything being imported. */
	reloadOnLibraryChange(reread);
</script>

<svelte:head><title>Tags</title></svelte:head>

<!-- A wall of cards, the same ones People, Sites and Collections are drawn as. -->
<EntityGrid
	rows={look.rows}
	title="Tags"
	icon="shoppingmode"
	drawn={shown.length}
	total={tags.total}
	loading={tags.loading}
	failed={tags.failed ? "The tags couldn't be loaded." : null}
	failure={tags.failure}
	measure={measureWall}
	joined={paging}
	noun="tags"
	indexed={lettered !== null}
	page={paging.showing}
	empty={emptyWallSays(
		'tags',
		prefix,
		Object.keys(narrowedBy).length > 0,
		session.isAdmin
			? 'A tag is a word that finds every file you put it on. Use Add tag to create one, then drag files onto it.'
			: 'Nobody has shared a tag with you yet.'
	)}
>
	{#snippet pager()}
		<Pager
			{...paging.said(shown.length)}
			total={tags.total}
			loading={!tags.loaded}
			noun="tags"
			onfirst={() => paging.goTo(0, tags.total)}
			onprevious={() => paging.step(-1, tags.total)}
			onnext={() => paging.step(1, tags.total)}
			onlast={() => paging.last(tags.total)}
			onjump={(position) => paging.goTo(position - 1, tags.total)}
		/>
	{/snippet}

	<!-- After the count, so the line coming and going moves nothing. -->
	{#snippet status()}
		{#if held.waiting > 0}
			<Button tone="secondary" icon="arrow_upward" onclick={() => held.letIn()}>
				Show {held.waiting.toLocaleString()} new
			</Button>
		{/if}
	{/snippet}

	{#snippet controls()}
		<!-- The box and the Add, in the one shape every entity wall wears (see `WallControls`). -->
		<WallControls
			noun="tag"
			plural="tags"
			bind:term
			onsettled={(typed) => words.write(address.url, typed)}
			maxlength={64}
			onadd={session.isAdmin ? () => void goto('/tags/new') : undefined}
		/>
		<!-- No rename form here: Rename opens the registry's box (`EntityWallFlows`), which keeps
		     the tag's colour through `tags.rename` and stops at a tag's 64 characters. -->
	{/snippet}

	{#each shown as tag, index (tag.id)}
		{#if tag.category_group && tag.category_group !== shown[index - 1]?.category_group}
			<div class="category" {...{ [BETWEEN_CARDS]: '' }}>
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
			<!-- The tag's own page, not a pre-filled Browse. A tag that was only a WORD writing a filter
			     would leave nowhere to say who turns up under it, which sites it comes from, or which
			     Photo Sets carry it. Its files are the first thing that page shows, so nothing is lost. -->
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
					<!-- The same declared verbs the bar draws, rendered as menu rows. -->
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
	<!-- The selection bar, in the frame's floating slot: positioned against the screen, so it
	     stands above the pager (the frame says how tall its footer is) and above a docked
	     corner player, rather than over both. Mounted after the wall, it would be outside the
	     frame, read no footer, and cover the pager whenever anything was picked. -->
	{#snippet floating()}
		{#if lettered !== null && tags.total > 0}
			<LetterIndex backwards={lettered === 'name_za'} onjump={(letter) => void jumpTo(letter)} />
		{/if}
		<EntitySelectionBar
			{selection}
			order={() => shown.map((one) => one.id)}
			noun="tag"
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

<!-- Every sheet a verb opens, drawn once for the wall by the registry. See the People wall. -->
<EntityWallFlows {verbs} />

<style>
	/* A heading over each category of a phone's rows, a little apart from the rows before it. */
	.category {
		padding-block: var(--space-4) var(--space-1);
	}
</style>
