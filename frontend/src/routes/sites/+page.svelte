<script lang="ts">
	import { untrack } from 'svelte';
	import { refusedMark } from '$lib/swap/refused';
	import { page as address } from '$app/state';
	import { WallWords, emptyWallSays, wordsIn } from '$lib/components/shell/wall-words';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { facetParams } from '$lib/components/shell/facet-labels';
	import { goto } from '$app/navigation';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
	import EntityCard from '$lib/components/entity/EntityCard.svelte';
	import EntitySelectionBar from '$lib/components/entity/EntitySelectionBar.svelte';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { ENTITY_OPINION_SORTS, UNIVERSAL_SORTS } from '$lib/grid/sort-state.svelte';
	import EntityWallFlows from '$lib/components/entity/EntityWallFlows.svelte';
	import { WallVerbs } from '$lib/components/entity/wall-verbs.svelte';
	import { menuVerbs } from '$lib/components/common/verbs';
	import { entityVerbs } from '$lib/components/entity/verbs';
	import { enrichBoxes, loadEnrichBoxes } from '$lib/entity/enrichment.svelte';
	import { fetchOnto } from '$lib/library/aimed-drop.svelte';
	import { dropTarget } from '$lib/components/common/drag-assign.svelte';
	import { siteRow } from '$lib/entity/site-row';
	import EntityGrid from '$lib/components/entity/EntityGrid.svelte';
	import { WallLook } from '$lib/components/entity/wall-look.svelte';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { filesSized, sizeOf } from '$lib/entity/entity-counts';
	import { cardCells } from '$lib/components/entity/entity-counts';
	import { people, SITES_PER_PAGE, sites, type Site } from '$lib/people/people.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import { CardPaging } from '$lib/grid/cards.svelte';
	import { anchorIn, forgetAnchor, rememberAnchor } from '$lib/grid/anchor';
	import { session } from '$lib/shell/session.svelte';
	import { announceDropped } from '$lib/library/bulk';
	import { addedFiles, staysPut } from '$lib/library/files-added';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';

	let askedFor = -1;
	let askedSize = -1;
	let askedNarrowing = '';
	let askedPrefix = '';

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

	const narrowedBy = $derived(facetParams('site', address.url.searchParams));
	const narrowedKey = $derived(JSON.stringify(narrowedBy));

	const paging = new CardPaging(SITES_PER_PAGE, 'wall.sites', true);
	paging.rested = (position) =>
		rememberAnchor(address.url, path, sites.items[position - paging.offset]?.id, position);

	const path = address.url.pathname;

	let arriving = true;

	const selection = new Selection();
	const gesture = new TileGesture(selection, () =>
		shown.filter((site) => !site.locked).map((site) => site.id)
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
		const here = shown.map((site) => site.id);
		untrack(() => selection.retain(here));
	});

	$effect(() => {
		const wanted = paging.offset;
		const size = paging.size;
		const narrowing = narrowedKey;
		const wantedPrefix = prefix;
		const stale = !sites.loaded;
		untrack(() => {
			if (arriving) {
				arriving = false;
				paging.arrive(anchorIn(address.url));
			}
			const narrowed = askedNarrowing !== narrowing || askedPrefix !== wantedPrefix;
			if (!stale && !narrowed && askedFor === wanted && askedSize === size) return;
			const moved = narrowed && askedNarrowing !== '';
			const at = moved ? 0 : wanted;
			if (paging.offset !== at) paging.offset = at;
			if (moved) {
				paging.forget();
				forgetAnchor(address.url, path);
			}
			askedFor = at;
			askedSize = size;
			askedNarrowing = narrowing;
			askedPrefix = wantedPrefix;
			void sites.fill(paging, sites.sort, narrowedBy, wantedPrefix).then(() => {
				if (paging.joins) return;
				rememberAnchor(address.url, path, sites.items[0]?.id, paging.offset);
			});
		});
	});

	async function heart(site: Site, favorite: boolean) {
		try {
			await sites.setFavorite(site.id, favorite);
		} catch (error) {
			toasts.show("Sift couldn't save your favorite", { tone: 'error', failure: error });
		}
	}

	async function rate(site: Site, rating: number | null) {
		try {
			await sites.setRating(site.id, rating);
		} catch (error) {
			toasts.show("Sift couldn't save your rating", { tone: 'error', failure: error });
		}
	}

	const shown = $derived(sites.items);

	const look = new WallLook('sites', 'cards');

	const mine = Symbol('sites-wall');

	$effect(() => {
		screenBar.publish(mine, {
			filterable: true,
			subject: 'site',
			count: sites.loaded ? sites.total : undefined,
			resizable: true,
			playable: 'Open a Site to play its files',
			sorts: look.offered([...UNIVERSAL_SORTS, ...ENTITY_OPINION_SORTS]),
			sort: sites.sort,
			onSort: (next) => {
				if (look.took(next)) return;
				paging.offset = 0;
				askedFor = 0;
				forgetAnchor(address.url, path);
				paging.forget();
				void sites.fill(paging, next, undefined, prefix);
			}
		});
	});

	$effect(() => () => screenBar.release(mine));

	$effect(() => {
		if (session.isAdmin) loadEnrichBoxes();
	});

	function reread() {
		void sites.fill(paging, sites.sort, undefined, prefix);
	}

	const verbs = new WallVerbs({
		kind: () => 'site',
		rows: () =>
			shown.map((site) => ({
				id: site.id,
				name: site.name,
				count: site.asset_count,
				favorite: site.favorite,
				hidden: site.hidden,
				rating: site.rating,
				pinned: site.pinned,
				picture: siteRow(site).picture
			})),
		changed: () => reread(),
		clear: () => selection.clear(),
		pins: true
	});

	function targetIds(id: string): string[] {
		return selection.has(id) ? selection.ordered(shown.map((one) => one.id)) : [id];
	}

	const pickedIds = $derived(selection.ordered(shown.map((one) => one.id)));

	const enrichment = verbs.enrichment('site');

	async function fileDropped(assetIds: string[], siteId: string) {
		const site = sites.byId(siteId);
		const named = site ? thing('site', siteId, site.name) : 'that Site';
		try {
			const done = await people.filedUnder(assetIds, [siteId]);
			announceDropped(done, assetIds.length, {
				added: ['Filed ', addedFiles(done), ' under ', named, staysPut(done)],
				already: ['Already filed under ', named]
			});
		} catch (error) {
			toasts.show("Sift couldn't file those files under that Site", {
				tone: 'error',
				failure: error
			});
		}
	}

	reloadOnLibraryChange(reread);
</script>

<svelte:head><title>Sites</title></svelte:head>

<EntityGrid
	rows={look.rows}
	icon="public"
	title="Sites"
	drawn={shown.length}
	total={sites.total}
	loading={sites.loading}
	measure={paging.cards}
	joined={paging}
	noun="Sites"
	page={paging.showing}
	failed={sites.failed ? "Sift couldn't load the Sites." : null}
	failure={sites.failure}
	empty={emptyWallSays(
		'Sites',
		prefix,
		Object.keys(narrowedBy).length > 0,
		session.isAdmin
			? 'No Sites yet. Sift adds a Site the first time you download from it.'
			: 'No Sites yet.'
	)}
>
	{#snippet pager()}
		<Pager
			{...paging.said(shown.length)}
			total={sites.total}
			loading={!sites.loaded}
			noun="Sites"
			onfirst={() => paging.goTo(0, sites.total)}
			onprevious={() => paging.step(-1, sites.total)}
			onnext={() => paging.step(1, sites.total)}
			onlast={() => paging.last(sites.total)}
			onjump={(position) => paging.goTo(position - 1, sites.total)}
		/>
	{/snippet}

	{#snippet controls()}
		<WallControls
			noun="Site"
			plural="Sites"
			bind:term
			onsettled={(typed) => words.write(address.url, typed)}
			onadd={session.isAdmin ? () => void goto('/sites/new') : undefined}
		/>
	{/snippet}

	{#each shown as site (site.id)}
		{@const target = dropTarget({
			kind: 'asset',
			targetId: site.id,
			onassign: fileDropped,
			onlink: session.isAdmin ? (url, id) => void fetchOnto(url, 'site', id, site.name) : undefined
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
				href="/sites/{site.id}"
				swapAs={{ kind: 'site', id: site.id, refused: refusedMark(site) }}
				dropping={target.over}
				droppingKind="site"
				name={site.name}
				glyph={look.rows ? 'public' : undefined}
				locked={site.locked}
				counts={cardCells('site', site.id, `/sites/${site.id}`, site.counts)}
				siteName={site.name}
				siteIcon={site.icon}
				selected={selection.has(site.id)}
				id={site.id}
				onpressstart={(event) => gesture.pressStart(site.id, event)}
				onpressend={() => gesture.pressEnd()}
				onclickcapture={(event) => gesture.clicked(site.id, event)}
				coverAssetId={site.cover_asset_id}
				coverUploadId={site.cover_upload_id}
				coverAtMs={site.cover_at_ms}
				coverFrame={site.cover_frame}
				art={site.art}
				shared={site.shared}
				restricted={site.restricted}
				shared_here={site.shared_here}
				restricted_here={site.restricted_here}
				guests_off={site.guests_off}
				hidden={site.hidden}
				onsharing={session.isAdmin ? () => verbs.askToShare([site.id]) : undefined}
				onhidden={() => verbs.askAboutHidden(site.id)}
				detail={filesSized(site.asset_count, sizeOf(site))}
				favorite={site.favorite}
				pinned={site.pinned}
				rating={site.rating}
				onfavorite={(next) => heart(site, next)}
				onrate={(next) => rate(site, next)}
			>
				{#snippet menu()}
					<VerbMenuItems
						ids={targetIds(site.id)}
						subjectId={site.id}
						verbs={menuVerbs(
							entityVerbs({
								isAdmin: session.isAdmin,
								count: targetIds(site.id).length,
								showingHidden: verbs.allHidden(targetIds(site.id)),
								pinned: verbs.allPinned(targetIds(site.id)),
								favorite: verbs.allFavorite(targetIds(site.id)),
								rating: verbs.sharedRating(targetIds(site.id)),
								handlers: verbs.handlers,
								keptLocal: enrichment.allKeptLocal(targetIds(site.id)),
								keptFromSwaps: verbs.keptFromSwaps(targetIds(site.id)),
								enrichRefused: enrichment.anyRefused(targetIds(site.id)),
								...(enrichment.why(targetIds(site.id))
									? { enrichWhy: enrichment.why(targetIds(site.id)) as string }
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
		<EntitySelectionBar
			{selection}
			order={() => shown.map((site) => site.id)}
			noun="Site"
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
