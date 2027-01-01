<script lang="ts">
	import { filesSaid } from '$lib/entity/entity-counts';
	import type { Snippet } from 'svelte';
	import { untrack } from 'svelte';
	import { page as address } from '$app/state';
	import Tile from '$lib/components/Tile.svelte';
	import TileControls from '$lib/components/TileControls.svelte';
	import { startAssign } from '$lib/components/common/drag-assign.svelte';
	import { anchorIn, forgetAnchor, rememberAnchor } from '$lib/grid/anchor';
	import { WalkBack } from '$lib/grid/walk-back';
	import { openAsset, type Continues } from '$lib/player/asset-view';
	import { asNeighbour, wallRun } from './wall-run';
	import { toasts } from '$lib/shell/toasts.svelte';
	import ActionBar from '$lib/components/common/ActionBar.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import FileVerbs from '$lib/components/common/FileVerbs.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import VerbButtons from '$lib/components/common/VerbButtons.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import VerbMore from '$lib/components/common/VerbMore.svelte';
	import { TILE_ID, TileGesture } from '$lib/components/common/tile-gesture.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageAbove from '$lib/components/shell/PageAbove.svelte';
	import SearchRefused from '$lib/components/shell/SearchRefused.svelte';
	import { unreadIn, unreadSays } from '$lib/search/refusal';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { asQuery } from '$lib/components/shell/filter-bar.svelte';
	import { besideTheAddress } from '$lib/components/shell/facet-labels';
	import { wallHeld } from '$lib/components/entity/TabLayer.svelte';
	import type { IconName } from '$lib/design/icons';
	import HiddenDialog from '$lib/components/HiddenDialog.svelte';
	import type { ShareTarget } from '$lib/library/sharing';
	import { coverage } from '$lib/jobs/semantic-runs.svelte';
	import {
		libraryChanges,
		onAssetStateChange,
		onFilesGone,
		whenChanged
	} from '$lib/library/changes.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { swapIsFull, swapMode } from '$lib/swap/mode.svelte';
	import { sayFileRefused } from '$lib/swap/refused';
	import { SwapSelection } from '$lib/swap/sweep.svelte';
	import { live, liveWords } from '$lib/shell/live.svelte';
	import { capture } from '$lib/capture/capture.svelte';
	import { appearance } from '$lib/theme/appearance.svelte';
	import { dragOut } from '$lib/capture/copy-out';
	import ImportingLine from '$lib/components/ImportingLine.svelte';
	import ImportSkeleton from '$lib/components/ImportSkeleton.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import TileSkeleton from '$lib/components/common/TileSkeleton.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import {
		ASSET_SOURCE,
		Grid,
		LOOP_SOURCE,
		stretchOf,
		type GridItem,
		type PageStart,
		type RowSource,
		type WallHandle
	} from '$lib/grid/grid.svelte';
	import { barShape } from '$lib/components/common/verbs';
	import { withoutVerbs, type Verb, type VerbId } from '$lib/grid/verbs';
	import { handingLoops } from '$lib/theater/hand-loops';
	import { RANDOM } from '$lib/grid/sort-state.svelte';
	import { WallWindow } from '$lib/grid/wall-window.svelte';
	import { pickedSize } from '$lib/grid/picked-size.svelte';
	import { WallPicks } from '$lib/grid/wall-picks.svelte';
	import { asksWhyLeftOut } from '$lib/library/left-out';
	import { WallOrder } from './wall-order.svelte';
	import { WallMedia, fileArriving, stillFor, stillMissing } from './wall-media.svelte';
	import { WallCatchUp } from './wall-catch-up.svelte';
	import { Reader } from './wall-reader.svelte';
	import { JoinedWall } from './wall-joined.svelte';
	import NextFilesFailed from './NextFilesFailed.svelte';
	import WallScrubber from './WallScrubber.svelte';

	interface Wall {
		query: Record<string, string>;
		title: string;
		emptyAction?: Snippet;
		tools?: Snippet;
		lede?: Snippet;
		notice?: Snippet;
		above?: Snippet;
		beneath?: Snippet;
		background?: Snippet;
		beside?: Snippet;
		crumbs?: Crumb[];
		titleHidden?: boolean;
		fixedSort?: string;
		menuExtra?: Snippet<[GridItem, { forget: (id: string) => void }]>;
		menuExtraGrouped?: boolean;
		extraVerbs?: (rowIds: string[], grid: WallHandle) => Verb[];
		source?: RowSource;
		filesQuery?: Record<string, string>;
		words?: string;
		hideVerbs?: readonly VerbId[];
		pinnable?: boolean;
		titleLevel?: 1 | 2;
		icon?: IconName;
		oncount?: (total: number) => void;
	}

	interface NoFiles {
		empty: string;
		nothing: Snippet<[failure?: unknown]>;
	}

	type Props = Wall &
		((Pick<NoFiles, 'empty'> & Partial<NoFiles>) | (Pick<NoFiles, 'nothing'> & Partial<NoFiles>));

	let {
		query,
		title,
		empty,
		nothing,
		emptyAction,
		tools,
		lede,
		notice,
		above,
		beneath,
		background,
		beside,
		crumbs,
		titleHidden = false,
		fixedSort,
		titleLevel = 1,
		icon,
		oncount,
		menuExtra,
		menuExtraGrouped = false,
		extraVerbs,
		source = ASSET_SOURCE,
		filesQuery,
		words,
		hideVerbs = [],
		pinnable = false
	}: Props = $props();

	const showingHidden = $derived(query.hidden === 'true');

	let hiddenAbout = $state<ShareTarget | null>(null);
	let hiddenOpen = $state(false);

	function askAboutHidden(id: string) {
		hiddenAbout = { type: 'item', id, label: grid.byId.get(id)?.original_filename ?? 'this file' };
		hiddenOpen = true;
	}

	const grid = new Grid(untrack(() => source));

	$effect.pre(() => {
		grid.leftOutAsked = asksWhyLeftOut(query);
	});

	function fileOf(item: GridItem): string {
		return item.asset_id ?? item.id;
	}

	function rowsAbout(fileId: string): string[] {
		return grid.items.filter((each) => fileOf(each) === fileId).map((each) => each.id);
	}

	function rowsAboutAll(fileIds: readonly string[]): string[] {
		const files = new Set(fileIds);
		return grid.items.filter((each) => files.has(fileOf(each))).map((each) => each.id);
	}

	function rowFor(fileId: string): GridItem | undefined {
		return grid.items.find((each) => fileOf(each) === fileId);
	}

	function offered(all: Verb[], rows: string[]): Verb[] {
		if (source.path !== LOOP_SOURCE.path) return withoutVerbs(all, hideVerbs);
		const open = (row: string) => !(grid.byId.get(row) ?? selection.beyond(row))?.concealed;
		const handing = handingLoops(
			all,
			() => selection.asPicked(rows).filter(open),
			() => selection.clear()
		);
		return withoutVerbs(handing, hideVerbs);
	}

	const liveLine = $derived(liveWords(live.standing));

	let scroller = $state<HTMLElement | null>(null);
	let contentBox = $state<HTMLElement | null>(null);
	const shown = new WallWindow(() => grid.wall);

	const selection = new WallPicks({
		grid,
		query: () => order.fullQuery,
		fileOf,
		wall: address.url.pathname
	});
	const selecting = $derived(selection.count > 0);
	const picks = $derived(source.path === LOOP_SOURCE.path ? 'Loop' : 'file');
	const pickedBytes = pickedSize(() => selection.files([...selection.ids]));
	const gesture = new TileGesture(selection, () => grid.items.map((each) => each.id));

	const swapPicks = new SwapSelection(() => {
		const onPage = new Set(grid.items.map((item) => item.id));
		const beyond = selection.rowsBeyond.filter((item) => !onPage.has(item.id));
		return [...grid.items, ...beyond].map((item) => ({
			id: item.id,
			file: fileOf(item),
			name: item.original_filename ?? 'An unnamed file',
			concealed: Boolean(item.concealed),
			refused: refusedInSwaps(item)
		}));
	});
	function refusedInSwaps(item: GridItem): boolean {
		return item.swap_refused === true;
	}
	const swapGesture = new TileGesture(swapPicks, () => grid.items.map((each) => each.id));
	const swapping = $derived(swapMode.on);

	$effect(() => {
		if (!swapping || selection.count === 0) return;
		const whole = selection.everything !== null;
		untrack(() => {
			if (whole) return void selection.forASwap();
			const left = swapPicks.adopt(selection.ordered(grid.items.map((each) => each.id)));
			selection.clear();
			if (left.length > 0) toasts.show(swapIsFull(left), { tone: 'error' });
		});
	});

	const pressStart = (id: string, event: PointerEvent) => {
		if (!swapping) {
			gesture.pressStart(id, event);
			return;
		}
		swapPicks.takeUp();
		swapGesture.pressStart(id, event);
	};
	const pressEnd = () => {
		gesture.pressEnd();
		swapGesture.pressEnd();
	};

	function swapClicked(item: GridItem, event: MouseEvent): void {
		if (refusedInSwaps(item)) {
			event.preventDefault();
			event.stopPropagation();
			void sayFileRefused(fileOf(item), item.concealed ? null : item.original_filename);
			return;
		}
		swapGesture.clicked(item.id, event);
		const taken = event.defaultPrevented;
		event.preventDefault();
		event.stopPropagation();
		if (taken || item.concealed) return;
		swapPicks.toggle(item.id);
	}

	onFilesGone((ids) => grid.forgetMany(rowsAboutAll(ids)));

	onAssetStateChange((state) => {
		for (const row of rowsAbout(state.asset_id)) {
			grid.setState(
				row,
				{ favorite: state.favorite, rating: state.rating, views: state.views },
				stillBelongs
			);
		}
		if (order.hangsOnOpinions) current.opinionMoved();
	});

	function onEscape(event: KeyboardEvent) {
		if (swapping) swapPicks.takeUp();
		if ((swapping ? swapGesture : gesture).undoKeys(event)) {
			event.preventDefault();
			event.stopPropagation();
			return;
		}
		if (event.key !== 'Escape' || address.state.asset) return;
		if (gesture.escaped(event)) event.stopPropagation();
	}

	$effect(() => {
		const ids = grid.items.map((each) => each.id);
		untrack(() => selection.retain(ids));
	});

	const order = new WallOrder({
		query: () => query,
		source: () => source,
		fixedSort: () => fixedSort,
		pinnable: () => pinnable
	});

	$effect(() => selection.asks(order.fullQuery));
	$effect(() => () => selection.leave());

	const reader = new Reader({
		grid,
		shown,
		media: () => media,
		picking: () => selecting || swapping
	});
	const current = new WallCatchUp({
		grid,
		order,
		source: () => source,
		media: () => media,
		reader,
		shown,
		remember: () => rememberWhereWeAre()
	});
	const media = new WallMedia(grid, fileOf);

	const handedOver = $derived(appearance.importingTiles ? capture.imports : []);

	whenChanged(libraryChanges, current.pace);

	let start = $state<PageStart>({ at: 0 });
	const walk = new WalkBack();

	const joined = new JoinedWall({
		grid,
		shown,
		source: () => source,
		query: () => order.fullQuery,
		picking: () => selecting || swapping,
		remember: (id, position) => {
			if (source.anchored && !address.state.asset) rememberAnchor(address.url, path, id, position);
		},
		turn: turnTo
	});

	$effect(() => {
		if (order.describedMatters) void coverage.load();
	});

	const mine = Symbol('asset-grid');
	const leaving = wallHeld();

	const barQuery = $derived<Record<string, string>>(
		besideTheAddress(
			{ ...(source.files ?? {}), ...(filesQuery ?? query) },
			asQuery(new URLSearchParams(address.url.search))
		)
	);

	$effect(() => {
		if (leaving()) return;
		screenBar.publish(mine, {
			query: barQuery,
			fixed: Object.keys(source.files ?? {}),
			count: grid.loaded > 0 || !grid.loading ? grid.total : undefined,
			filterable: source.filterable,
			username: grid.username,
			words,
			sorts: fixedSort ? [] : order.sortOptions,
			sort: order.sort,
			onSort: (next) => order.choose(next),
			resizable: true,
			playable: true
		});
	});

	$effect(() => () => screenBar.release(mine));
	$effect(() => () => grid.leave());

	let arriving = true;

	$effect(() => {
		void order.asked;
		void order.askedOrder;
		untrack(() => {
			walk.forget();
			const named = arriving && source.anchored ? anchorIn(address.url) : null;
			arriving = false;
			if (named) {
				start = { from: named.from, near: named.near };
				return;
			}
			start = { at: 0 };
			forgetTheAnchor();
		});
	});

	$effect(() => {
		void order.asked;
		void order.askedOrder;
		void grid.pageRows;
		const at = start;
		untrack(() => {
			const asked = grid.ask(`${order.asked}\n${order.askedOrder}`, order.fullQuery, at);
			void asked?.then(rememberWhereWeAre);
		});
	});

	$effect(() => {
		void order.asked;
		void order.askedOrder;
		void start;
		untrack(() => {
			if (grid.joins) joined.begin();
			else if (scroller) scroller.scrollTop = 0;
		});
	});

	function forgetTheAnchor() {
		if (!source.anchored) return;
		forgetAnchor(address.url, path);
	}

	function rememberWhereWeAre() {
		if (grid.joins) return joined.remember();
		if (!source.anchored) return;
		rememberAnchor(address.url, path, grid.items[0]?.id, grid.offset);
	}

	const path = address.url.pathname;

	function turnTo(next: PageStart) {
		walk.forget();
		start = next;
	}

	function measure() {
		if (!scroller || !contentBox) return;
		if (scroller.clientHeight === 0 || contentBox.clientWidth === 0) return;
		const style = getComputedStyle(contentBox);
		const padding = parseFloat(style.paddingLeft) + parseFloat(style.paddingRight);
		const vertical = parseFloat(style.paddingTop) + parseFloat(style.paddingBottom);
		grid.containerWidth = Math.max(0, contentBox.clientWidth - padding);
		grid.screenHeight = Math.max(0, scroller.clientHeight - vertical);
		shown.look();
	}

	function watchSize(parts: { scroller: HTMLElement; content: HTMLElement }): () => void {
		scroller = parts.scroller;
		contentBox = parts.content;
		measure();
		const unlisten = joined.follow(parts.scroller);
		if (typeof ResizeObserver === 'undefined') return unlisten;
		const observer = new ResizeObserver(() => measure());
		observer.observe(parts.scroller);
		observer.observe(parts.content);
		return () => {
			observer.disconnect();
			unlisten();
		};
	}

	function runReader(): Continues {
		return wallRun({
			source,
			query: order.fullQuery,
			from: grid.offset,
			total: grid.total,
			shuffles: order.offers(RANDOM)
		});
	}

	function openRow(item: GridItem) {
		const { at, until } = stretchOf(item);
		const loop = source.path === LOOP_SOURCE.path && item.asset_id ? item.id : null;
		openAsset(fileOf(item), grid.items.map(asNeighbour), at, until, runReader(), loop);
	}

	function targetRows(id: string): string[] {
		return selection.has(id) ? selection.ordered(grid.items.map((each) => each.id)) : [id];
	}

	function wallVerbs(rows: string[]): Verb[] {
		const row = (id: string) => grid.byId.get(id) ?? selection.beyond(id);
		return extraVerbs?.(rows, { forget: letGoOf, row }) ?? [];
	}

	function letGoOf(id: string): void {
		grid.forget(id);
		if (selection.beyondScreen && selection.has(id)) selection.clear();
	}

	function stillBelongs(item: { favorite: boolean }): boolean {
		if (query.fav === 'yes') return item.favorite;
		if (query.fav === 'no') return !item.favorite;
		return true;
	}

	$effect(() => {
		if (!grid.loading) oncount?.(grid.total);
	});
</script>

<svelte:window onresize={measure} onkeydown={onEscape} />
<svelte:document onvisibilitychange={() => current.payWhatIsOwed()} />

<FileVerbs
	items={grid.items}
	{showingHidden}
	{pinnable}
	picks={selection}
	mediaOf={(file) => selection.rowsBeyond.find((one) => fileOf(one) === file)?.media_type}
	around={{
		lookup: (id) => rowFor(id),
		selection,
		setState: (id, state, keep) => {
			for (const row of rowsAbout(id)) grid.setState(row, state, keep);
		},
		forget: (id) => {
			for (const row of rowsAbout(id)) grid.forget(row);
		},
		forgetMany: (ids) => grid.forgetMany(rowsAboutAll(ids)),
		refresh: () => void current.catchUp(),
		stillBelongs,
		showingHidden: () => showingHidden
	}}
>
	{#snippet children(verbs)}
		{#snippet wall()}
			{#if handedOver.length > 0}
				<div class="row importing" style:height="{grid.rowHeight}px" style:gap="{grid.gutter}px">
					{#each handedOver as item (item.id)}
						<div class="slot" style:width="{grid.rowHeight}px" style:height="{grid.rowHeight}px">
							<ImportSkeleton name={item.name} />
						</div>
					{/each}
				</div>
			{/if}

			{#if !grid.complete && !grid.loading}
				<p class="stopped" role="status">
					Smart Search only checks the 500 closest matches. Change your search or remove a filter to
					find other files.
				</p>
			{/if}
			{#if order.describedMatters && !grid.loading && coverage.library > 0 && coverage.described < coverage.library}
				<p class="described">
					Smart Search has processed {coverage.described.toLocaleString()} of the {coverage.library.toLocaleString()}
					files Sift has so far.
				</p>
			{/if}
			{#each unreadIn(grid.problems) as problem, at (`${at}:${problem.field}:${problem.value}`)}
				<Problem message={unreadSays(problem)} />
			{/each}

			{#if grid.loading && grid.loaded === 0 && handedOver.length === 0}
				<Loading>
					<TileSkeleton rowHeight={grid.rowHeight} gutter={grid.gutter} caption={grid.caption} />
				</Loading>
			{:else if grid.failed && nothing}
				{@render nothing(grid.failure)}
			{:else if grid.failed}
				<p class="note">{grid.failed}</p>
			{:else if grid.refused && grid.nothingToDraw}
				<SearchRefused reason={grid.refused} {icon} />
			{:else if grid.nothingToDraw && handedOver.length === 0 && nothing}
				{@render nothing()}
			{:else if grid.nothingToDraw && handedOver.length === 0}
				<Empty scope="page" {icon} action={emptyAction}>{empty}</Empty>
			{:else}
				<div
					class="wall"
					role="list"
					class:joined={grid.joins}
					style:height="{grid.wall.height}px"
					bind:this={shown.box}
				>
					{#each shown.near as placed (placed.id)}
						{@const item = grid.byId.get(placed.id)}
						{#if item}
							<div
								{...{ [TILE_ID]: item.id }}
								{@attach (element) => media.observe(element, item.id)}
								class="placed"
								class:came-in={grid.cameIn.has(item.id)}
								style:width="{placed.width}px"
								style:height="{placed.height}px"
								style:transform="translate3d({placed.x}px, {placed.y}px, 0)"
								draggable={!item.concealed && !selection.wholeAt(item.id)}
								role="listitem"
								ondragstart={(event) => {
									if (
										dragOut(event, {
											id: fileOf(item),
											filename: item.original_filename ?? fileOf(item)
										})
									)
										return;
									startAssign(event, {
										kind: 'asset',
										ids: selection.files(targetRows(item.id))
									});
								}}
								onpointerdown={(event) => pressStart(item.id, event)}
								onpointerup={pressEnd}
								onpointerleave={pressEnd}
								onpointercancel={pressEnd}
								onclickcapture={(event) =>
									swapping ? swapClicked(item, event) : gesture.clicked(item.id, event)}
							>
								<ContextMenu onOpenChange={(open) => reader.menuOpen(open)}>
									<Tile
										{item}
										picked={!swapping && selection.has(item.id)}
										swapPicked={swapMode.on && swapMode.has('asset', fileOf(item))}
										swapRefused={swapping && refusedInSwaps(item)}
										width={placed.width}
										height={placed.height}
										thumbSrc={stillFor(item, source, fileOf)}
										near
										importing={fileArriving(item)}
										placeholder={stillMissing(item)}
										reason={item.verdict ?? undefined}
										{pinnable}
										previewSrc={media.previews.urlFor(item.id)}
										playing={media.playing(item.id)}
										onmark={session.isAdmin
											? () => {
													const on = [fileOf(item)];
													verbs.named('share', on)?.run?.(on);
												}
											: undefined}
										onhidden={() => askAboutHidden(fileOf(item))}
										onopen={() => openRow(item)}
										onhover={(id, hovering) => media.tileHovered(id, hovering)}
										controls={tileControls}
									/>

									{#snippet items()}
										{@const rows = targetRows(item.id)}
										{@const on = selection.files(rows)}
										{@const whole = selection.wholeAt(item.id)}
										<VerbMenuItems
											ids={on}
											subjectId={fileOf(item)}
											heading={filesSaid(whole?.count ?? on.length)}
											verbs={[
												...offered(
													verbs.menu(on, whole || on.length > 1 ? undefined : fileOf(item), whole),
													rows
												),
												...wallVerbs(rows)
											]}
											extra={menuExtra && !item.concealed ? own : undefined}
											extraGrouped={menuExtraGrouped}
										/>
										{#snippet own()}
											{@render menuExtra?.(item, { forget: (id) => grid.forget(id) })}
										{/snippet}
									{/snippet}
								</ContextMenu>
								{#if grid.caption > 0}
									{@const caption = item.name ?? item.left_out ?? ''}
									<p class="caption" style:height="{grid.caption}px">
										{#if caption}
											<Tooltip label={caption} placement="top" stretch shrinks>
												<span class="caption-words">{caption}</span>
											</Tooltip>
										{/if}
									</p>
								{/if}
							</div>
						{/if}
					{/each}
				</div>
				{#if joined.failed === 'after'}<NextFilesFailed onagain={() => joined.again()} />{/if}
			{/if}
		{/snippet}

		<PageFrame
			{crumbs}
			footer={grid.total > 0 || grid.loading ? pagerFooter : undefined}
			onbody={watchSize}
			fillBody={background !== undefined}
			arrival={() => grid.showing}
		>
			{#snippet header()}
				{#if above}
					<PageAbove>{@render above()}</PageAbove>
				{/if}

				<PageHeader
					{title}
					{icon}
					{beside}
					{lede}
					{titleHidden}
					level={titleLevel}
					count={grid.loaded > 0 || !grid.loading ? grid.total : undefined}
					bytes={grid.totalBytes}
				>
					{#snippet status()}
						{@render notice?.()}
						{#if liveLine}
							<span class="paused" role="status">{liveLine}</span>
						{/if}
						<ImportingLine />
						<span class="unseen" role="status">
							{#key reader.batch}
								{#if reader.said > 0}
									{reader.said.toLocaleString()} {reader.said === 1 ? picks : `${picks}s`} added
								{/if}
							{/key}
						</span>
					{/snippet}

					{#snippet controls()}
						{@render tools?.()}
					{/snippet}
				</PageHeader>

				{#if beneath}
					<div class="beneath">{@render beneath()}</div>
				{/if}
			{/snippet}

			{#if background}
				<ContextMenu triggerClass="wall-ground" onOpenChange={reader.menuOpen}>
					{@render wall()}
					{#snippet items()}{@render background()}{/snippet}
				</ContextMenu>
			{:else}
				{@render wall()}
			{/if}

			{#snippet floating()}
				<HiddenDialog bind:open={hiddenOpen} target={hiddenAbout} />
				<WallScrubber {...joined.said} onjump={joined.jumpTo} />

				{@const rows = selection.ordered(grid.items.map((each) => each.id))}
				{@const on = selection.files(rows)}
				{@const all = verbs.bar(on, selection.everything)}
				{@const shape = barShape([...offered(all, rows), ...wallVerbs(rows)])}

				<ActionBar
					count={selection.count}
					noun={picks}
					total={grid.total}
					onclear={() => selection.clear()}
					{...pickedBytes.bar}
					{...selection.bar}
				>
					{#snippet actions()}
						<VerbButtons ids={on} verbs={shape.named} />
					{/snippet}
					{#snippet overflow()}
						<VerbMore
							ids={on}
							verbs={shape.rest}
							count={selection.count}
							noun={picks}
							door={shape.door}
						/>
					{/snippet}
				</ActionBar>
			{/snippet}
		</PageFrame>
	{/snippet}
</FileVerbs>

{#snippet pagerFooter()}
	<Pager
		{...joined.said}
		loading={grid.loading && grid.loaded === 0}
		onfirst={() => turnTo({ at: 0 })}
		onprevious={() => (start = walk.previous(grid, source.anchored))}
		onnext={() => (start = walk.next(grid))}
		onlast={() => turnTo({ last: true })}
		onjump={joined.jumpTo}
		noun={source.noun}
	/>
{/snippet}

{#snippet tileControls(id: string)}
	{@const item = grid.byId.get(id)}
	{#if item}
		<TileControls
			id={fileOf(item)}
			favorite={item.favorite}
			rating={item.rating}
			onchange={(state) => {
				for (const row of rowsAbout(fileOf(item))) grid.setState(row, state, stillBelongs);
			}}
		/>
	{/if}
{/snippet}

<style>
	:global(.wall-ground) {
		display: block;
		min-block-size: 100%;
	}

	.beneath {
		min-inline-size: 0;
		margin-block-start: var(--space-3);
	}

	:global(.frame-body) .row:first-child,
	:global(.frame-body) .wall:first-child {
		margin-block-start: var(--space-2);
	}

	.row {
		display: flex;
		margin-bottom: var(--grid-gutter);
	}

	.wall {
		position: relative;
	}

	.wall.joined {
		overflow-anchor: none;
	}

	.placed {
		position: absolute;
		inset-block-start: 0;
		inset-inline-start: 0;
	}

	.came-in {
		animation: rise var(--dur-fast) var(--ease);
	}

	:global(:root[data-motion='reduce']) .came-in {
		animation: none;
	}

	.caption {
		position: absolute;
		inset-block-start: 100%;
		inset-inline: 0;
		box-sizing: border-box;
		margin: 0;
		padding-block-start: var(--space-1);
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
		white-space: nowrap;
		overflow: hidden;
	}

	.caption-words {
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
	}

	.importing .slot {
		flex: none;
	}

	.paused {
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	.stopped {
		margin-block-end: var(--space-3);
		color: var(--sift-warn);
		font: var(--text-label);
	}

	.described {
		margin-block-end: var(--space-3);
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	.note {
		color: var(--sift-ink-3);
		font: var(--text-body);
		padding: var(--space-6) 0;
	}
</style>
