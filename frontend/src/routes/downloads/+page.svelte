<script lang="ts">
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { counted } from '$lib/entity/entity-counts';
	import { onMount, tick, untrack } from 'svelte';
	import { page } from '$app/state';
	import { rowsToFill } from '$lib/components/common/to-fill';
	import { goto } from '$app/navigation';
	import { barShape, type Verb } from '$lib/components/common/verbs';
	import HeldRoom from '$lib/components/common/HeldRoom.svelte';
	import ActionBar from '$lib/components/common/ActionBar.svelte';
	import VerbButtons from '$lib/components/common/VerbButtons.svelte';
	import VerbMore from '$lib/components/common/VerbMore.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import NarrowBox from '$lib/components/common/NarrowBox.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import Tabs from '$lib/components/common/Tabs.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { noteFolderUse } from '$lib/shell/interface-state.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import CookiesSheet from '$lib/components/downloads/CookiesSheet.svelte';
	import { imports } from '$lib/library/imports.svelte';
	import { downloadChanges, settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import DownloadRow, {
		DOWNLOAD_ACTIONS,
		PHONE_ACTIONS,
		downloadColumns
	} from './DownloadRow.svelte';
	import PasteBox from './PasteBox.svelte';
	import DownloadOptions from './DownloadOptions.svelte';
	import {
		rememberRoom,
		rememberRows,
		rememberedRoom,
		rememberedRows
	} from '$lib/shell/remembered.svelte';
	import { openSettings } from '$lib/settings-ui/settings-view';
	import { openAsset } from '$lib/player/asset-view';
	import { session } from '$lib/shell/session.svelte';
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import { Connections, nameOf } from '$lib/settings-ui/connections-state.svelte';
	import { fetchSettings, saveSettings } from '$lib/settings-ui/settings';
	import { Changes, Sounds } from './sounds.svelte';
	import { FACTS_UNDER_THE_NAME, Narrow } from './narrow.svelte';
	import { forTheScreen, holdsALink, intoBox, SHARED, sharedLink } from './paste';
	import {
		DownloadQueue,
		FILTERS,
		PAGE,
		SORTS,
		canCancel,
		canGoFirst,
		canPause,
		canRemove,
		canResume,
		canRetry,
		lines,
		queueSortFrom,
		type BulkPreview,
		type DownloadItem,
		type PasteChoices,
		type QueueFilter,
		type QueueSort
	} from './queue.svelte';

	const queue = new DownloadQueue();
	const sounds = new Sounds();
	const changes = new Changes();
	const connections = new Connections();
	const selection = new Selection();
	const narrow = new Narrow();
	const stacked = new Narrow(FACTS_UNDER_THE_NAME);

	type SupportedSite = components['schemas']['SupportedSite'];

	let url = $state('');
	let dest = $state('');
	let remember = $state<boolean | null>(null);
	let optionsOpen = $state(false);
	const choices = $derived<PasteChoices>({ dest, remember });
	let now = $state(Math.floor(Date.now() / 1000));
	let found = $state<BulkPreview | null>(null);
	let sites = $state<SupportedSite[]>([]);
	let expanded = $state<string | null>(null);

	const QUEUE_ROWS = 'downloads.queue';
	$effect(() => {
		if (queue.loaded) rememberRows(QUEUE_ROWS, queue.total);
	});

	const ROW_ROOM = 'downloads.row';
	let rowsHeld = $state<HTMLElement>();
	$effect(() => {
		const first = queue.shown.length > 0 ? rowsHeld?.querySelector('.line') : null;
		if (first instanceof HTMLElement && first.offsetHeight > 0)
			rememberRoom(ROW_ROOM, first.offsetHeight);
	});

	const PAUSED_KEY = 'download.paused';
	let paused = $state(false);

	let cookiesOpen = $state(false);
	let cookiesSite = $state<string | null>(null);
	let cookiesRetry = $state<string | null>(null);

	let confirmCancel = $state(false);

	whenChanged(downloadChanges, () => void queue.refresh());

	whenChanged(settingChanges, () => {
		void sounds.load();
		void readSettings();
	});

	onMount(() => {
		void queue.refresh();
		void sounds.load();
		void readSettings();
		void readSites();
		void connections.load();
		imports.clearDownloadStatus();
		const clock = setInterval(() => (now = Math.floor(Date.now() / 1000)), 1000);
		return () => clearInterval(clock);
	});

	$effect(() => {
		for (const landing of changes.since(queue.items)) sounds.play(landing.kind);
	});

	async function readSettings() {
		try {
			const inDownloads = (await fetchSettings()).find((one) => one.name === 'Downloads');
			const entry = inDownloads?.settings?.find((one) => one.key === PAUSED_KEY);
			if (entry && typeof entry.value === 'boolean') paused = entry.value;
		} catch {}
	}

	async function setPaused(on: boolean) {
		const before = paused;
		paused = on;
		try {
			await saveSettings({ [PAUSED_KEY]: on });
		} catch {
			paused = before;
		}
	}

	let announced = $state('');
	$effect(() => {
		const running = queue.summary?.running ?? 0;
		const queued = queue.summary?.queued ?? 0;
		const milestone = queue.total > 0 ? `${running} downloading, ${queued} waiting` : '';
		if (milestone !== announced) announced = milestone;
	});

	async function readSites() {
		try {
			sites = await api.get<SupportedSite[]>('/supported-sites');
		} catch {}
	}

	const A_SET_OF_THINGS =
		/[?&]list=|\/playlist\b|\/channel\/|\/c\/|\/@[^/]+\/?$|\/user\/|\/users\/|\/profile\/|\/videos\/?$/i;

	async function submit() {
		const pasted = lines(url);
		if (pasted.length > 1) {
			const answer = await queue.submitMany(pasted, choices);
			if (answer) {
				landedIn();
				url = [...answer.refused.map((one) => one.url), ...answer.left_over].join('\n');
				found = null;
			}
			return;
		}
		const link = url.trim();
		if (!link) return;
		if (A_SET_OF_THINGS.test(link) && found === null) {
			const behind = (await queue.preview(link, choices)) ?? null;
			if (url.trim() !== link) return;
			found = behind;
			if (found) return;
		}
		await justOne();
	}

	async function justOne() {
		const link = url.trim();
		if (!link) return;
		if (await queue.submit(link, choices)) return;
		landedIn();
		empty(link);
	}

	function empty(link: string) {
		if (url.trim() !== link) return;
		url = '';
		found = null;
	}

	function landedIn() {
		noteFolderUse(dest);
	}

	async function takeThemAll() {
		const link = url.trim();
		if (!link) return;
		if (await queue.queueAll(link, choices)) return;
		landedIn();
		empty(link);
	}

	const expiredSites = $derived(
		connections.items
			.filter((one) => one.state === 'expired')
			.map((one) => nameOf(one.site, connections.sites))
	);

	function openCookies(site: string | null, retry: string | null = null) {
		cookiesSite = site;
		cookiesRetry = retry;
		cookiesOpen = true;
	}

	const ROW_HEIGHT = 48;
	const COLUMNED = {
		pick: 'tick',
		mark: 'mark',
		name: 'words',
		status: 'chip',
		size: 'figure',
		when: 'figure'
	} as const;
	const STACKED = { pick: 'tick', mark: 'mark', name: 'stacked' } as const;

	const picked = $derived(queue.items.filter((item) => selection.has(item.id)));
	const everyFirst = $derived(picked.length > 0 && picked.every(canGoFirst));
	const everyCancel = $derived(picked.length > 0 && picked.every(canCancel));
	const everyRemove = $derived(picked.length > 0 && picked.every(canRemove));
	const everyRetry = $derived(picked.length > 0 && picked.every(canRetry));
	const everyPause = $derived(picked.length > 0 && picked.every(canPause));
	const everyResume = $derived(picked.length > 0 && picked.every(canResume));
	const anyRunning = $derived(picked.some((item) => item.status === 'running'));

	const barVerbs = $derived.by((): Verb[] => {
		const built: Verb[] = [];
		if (everyPause) {
			built.push({
				id: 'pause',
				label: 'Pause',
				icon: 'pause',
				group: 'change',
				primary: true,
				run: () => void overPicked((id) => queue.pause(id))
			});
		}
		if (everyResume) {
			built.push({
				id: 'resume',
				label: 'Resume',
				icon: 'play_arrow',
				group: 'change',
				primary: true,
				run: () => void overPicked((id) => queue.resume(id))
			});
		}
		if (everyRetry) {
			built.push({
				id: 'retry',
				label: 'Try again',
				icon: 'sync',
				group: 'change',
				primary: true,
				run: () => void overPicked((id) => queue.retry(id))
			});
		}
		if (everyFirst) {
			built.push({
				id: 'first',
				label: 'Move to the front',
				icon: 'arrow_upward',
				group: 'change',
				run: () => void overPicked((id) => queue.first(id))
			});
		}
		if (everyRemove) {
			built.push({
				id: 'remove',
				label: 'Remove from the list',
				icon: 'delete',
				group: 'change',
				run: () => void removeRows()
			});
		}
		if (everyCancel) {
			built.push({
				id: 'cancel',
				label: 'Cancel',
				icon: 'close',
				destructive: true,
				run: () => {
					if (anyRunning) confirmCancel = true;
					else void overPicked((id) => queue.cancel(id));
				}
			});
		}
		return built;
	});
	const shape = $derived(barShape(barVerbs));
	const pickedIds = $derived(picked.map((item) => item.id));

	async function overPicked(act: (id: string) => Promise<void>) {
		const ids = picked.map((item) => item.id);
		selection.clear();
		for (const id of ids) await act(id);
	}

	async function removeOne(id: string) {
		await queue.removeRows([id]);
	}

	async function removeRows() {
		const ids = picked.map((item) => item.id);
		selection.clear();
		await queue.removeRows(ids);
	}

	function onKeydown(event: KeyboardEvent) {
		if (event.key !== 'Escape') return;
		if (screenBar.open !== null || event.defaultPrevented) return;
		if (!selection.isEmpty) selection.clear();
		else if (queue.filter !== 'all') void goto(addressFor({ show: 'all' }), QUIETLY);
		else if (queue.search) searchFor('');
		else return;
		event.preventDefault();
	}

	let box = $state<{ focus: () => void } | undefined>();

	function onPaste(event: ClipboardEvent) {
		if (!forTheScreen(event.target)) return;
		const text = event.clipboardData?.getData('text') ?? '';
		if (!holdsALink(text)) return;
		event.preventDefault();
		url = intoBox(url, text);
		found = null;
		box?.focus();
	}

	$effect(() => {
		const query = page.url.searchParams;
		if (!session.isAdmin || !SHARED.some((name) => query.has(name))) return;
		const link = sharedLink(query);
		untrack(() => {
			if (link !== null) {
				url = intoBox(url, link);
				found = null;
			}
			void goto(addressFor({}), QUIETLY);
		});
	});

	let pointedAt: string | null = null;

	$effect(() => {
		const wanted = page.url.searchParams.get('row') ?? page.url.searchParams.get('job');
		if (!wanted || wanted === pointedAt) return;
		pointedAt = wanted;
		void showRow(wanted);
	});

	async function showRow(pointer: string) {
		typed = '';
		const found = await queue.turnTo(pointer);
		if (!found) return;
		const id = found.id;
		selection.clear();
		selection.toggle(id);
		await tick();
		const at = queue.shown.findIndex((item) => item.id === id);
		const list = document.querySelector('ul[aria-label="Downloads"]');
		const row = at >= 0 ? list?.children[at] : undefined;
		if (row instanceof HTMLElement && typeof row.scrollIntoView === 'function') {
			row.scrollIntoView({ block: 'center' });
		}
	}

	const QUIETLY = { replace: true, reset: false } as const;

	function readShow(value: string | null): QueueFilter {
		return FILTERS.find((one) => one === value) ?? 'all';
	}

	const wantedShow = $derived(readShow(page.url.searchParams.get('show')));
	const wantedSites = $derived(
		page.url.searchParams.getAll('site').filter((one) => one.trim() !== '')
	);
	const wantedSitesKey = $derived(JSON.stringify(wantedSites));
	const wantedSort = $derived(queueSortFrom(page.url.searchParams.get('sort')));

	function addressFor(changes: Partial<{ show: QueueFilter; sort: QueueSort }>): string {
		const query = new URLSearchParams(page.url.search);
		query.delete('row');
		query.delete('job');
		for (const name of SHARED) query.delete(name);
		const show = changes.show ?? wantedShow;
		const sort = changes.sort ?? wantedSort;
		if (show !== 'all') query.set('show', show);
		else query.delete('show');
		if (sort !== 'newest') query.set('sort', sort);
		else query.delete('sort');
		const text = query.toString();
		return text ? `/downloads?${text}` : '/downloads';
	}

	$effect(() => {
		const show = wantedShow;
		const sites: string[] = JSON.parse(wantedSitesKey);
		const sort = wantedSort;
		if (
			show === queue.filter &&
			wantedSitesKey === JSON.stringify(queue.siteNames) &&
			sort === queue.sort
		) {
			return;
		}
		selection.clear();
		void queue.narrow({ filter: show, siteNames: sites, sort });
	});

	const tabs = $derived(queue.tabs.map((tab) => ({ ...tab, href: addressFor({ show: tab.id }) })));

	const barOwner = Symbol('downloads');

	$effect(() => {
		screenBar.publish(barOwner, {
			filterable: true,
			subject: 'download',
			count: queue.matched,
			sorts: SORTS,
			sort: wantedSort,
			onSort: (next) => void goto(addressFor({ sort: queueSortFrom(next) }), QUIETLY)
		});
	});

	$effect(() => () => screenBar.release(barOwner));

	let typed = $state('');
	let typing: ReturnType<typeof setTimeout> | undefined;
	function searchFor(text: string) {
		typed = text;
		clearTimeout(typing);
		typing = setTimeout(() => void queue.narrow({ search: text }), text ? 250 : 0);
	}

	const lastPage = $derived(Math.max(0, Math.ceil(queue.matched / PAGE) - 1) * PAGE);

	const nothingMatches = $derived(
		queue.search
			? 'No matches.'
			: queue.siteNames.length === 1
				? `Nothing from ${queue.siteNames[0]} is in this tab.`
				: queue.siteNames.length > 1
					? 'Nothing from the Sites you chose is in this tab.'
					: 'No downloads here.'
	);
</script>

<svelte:head><title>Downloads</title></svelte:head>

<svelte:window onkeydown={onKeydown} onpaste={onPaste} />

<PageFrame footer={queue.total > 0 ? pagerFooter : undefined}>
	{#snippet header()}
		<HeldRoom what="downloads.head" waiting={!queue.loaded && !queue.problem}>
			<PageHeader title="Downloads" icon="download" count={queue.inSites}>
				{#snippet controls()}
					<div class="head-acts" class:phone={phoneWidth.yes}>
						<DownloadOptions
							bind:open={optionsOpen}
							bind:dest
							bind:remember
							expired={expiredSites}
							waiting={imports.sitesWaiting}
							oncookies={() => openCookies(null)}
						/>
						{#if queue.total > 0 || paused}
							<span class="act-slot">
								<Tooltip
									label={paused
										? 'Start downloads that are waiting'
										: 'Pause downloads that are waiting. Downloads in progress will finish'}
								>
									<Button
										icon={paused ? 'play_arrow' : 'pause'}
										onclick={() => void setPaused(!paused)}
									>
										{paused ? 'Resume the queue' : 'Pause the queue'}
									</Button>
								</Tooltip>
							</span>
						{:else if !queue.loaded && !queue.problem && rememberedRows(QUEUE_ROWS, 0) > 0}
							<span class="act-slot">
								<span class="verb-unread" aria-hidden="true"><Skeleton shape="block" fill /></span>
							</span>
						{/if}
					</div>
				{/snippet}
			</PageHeader>
		</HeldRoom>
	{/snippet}

	<PasteBox
		bind:this={box}
		bind:value={url}
		{dest}
		onask={() => (optionsOpen = true)}
		busy={queue.busy}
		error={queue.submitError}
		repeated={queue.repeated}
		{sites}
		{found}
		narrow={narrow.yes}
		onsubmit={() => void submit()}
		onall={() => void takeThemAll()}
		onjustone={() => void justOne()}
	/>

	<Problem message={queue.problem} />

	<p class="unseen" role="status" aria-live="polite">{announced}</p>

	{#if queue.total > 0 || (!queue.loaded && !queue.problem)}
		<div class="strip">
			<HeldRoom what="downloads.narrowing" waiting={!queue.loaded && !queue.problem}>
				<div class="narrowing">
					<Tabs {tabs} current={queue.filter} label="Which downloads to show" />
					<NarrowBox
						class="find"
						value={typed}
						oninput={(event: Event) => searchFor((event.currentTarget as HTMLInputElement).value)}
						placeholder="Search downloads"
						label="Search downloads"
					/>
				</div>
			</HeldRoom>
		</div>
	{/if}

	{#if !queue.loaded}
		{#if !queue.problem}
			<Loading>
				<RowSkeleton
					rows={rowsToFill(ROW_HEIGHT)}
					columns={downloadColumns(stacked.yes)}
					cells={stacked.yes ? STACKED : COLUMNED}
					actions={narrow.yes ? PHONE_ACTIONS : DOWNLOAD_ACTIONS}
					folds
					room={rememberedRoom(ROW_ROOM)?.[0]}
				/>
			</Loading>
		{/if}
	{:else if queue.total === 0}
		<Empty scope="page" icon="download" title="Nothing downloading">
			Paste a link to download its files. Sift automatically files each download under the Username
			that posted it.
			{#snippet action()}
				{#if sites.length > 0}
					<Button onclick={() => openSettings('sites', 'sites.supported')}>
						Open supported Sites
					</Button>
				{/if}
			{/snippet}
		</Empty>
	{:else if queue.shown.length === 0}
		<Empty icon="history" scope="block">{nothingMatches}</Empty>
	{:else}
		{#key `${stacked.yes}:${narrow.yes}`}
			<div class="rows-held" bind:this={rowsHeld}>
				<DataRows
					items={queue.shown}
					key={(item: DownloadItem) => item.id}
					label="Downloads"
					columns={downloadColumns(stacked.yes)}
					actions={narrow.yes ? PHONE_ACTIONS : DOWNLOAD_ACTIONS}
					folds
				>
					{#snippet row(item: DownloadItem)}
						<DownloadRow
							{item}
							{now}
							selected={selection.has(item.id)}
							onselect={(id: string, on: boolean, event?: MouseEvent) =>
								event
									? selection.pick(
											id,
											event,
											queue.shown.map((one) => one.id)
										)
									: selection.toggle(id)}
							expanded={expanded === item.id}
							onexpand={(id: string) => (expanded = expanded === id ? null : id)}
							oncancel={(id) => queue.cancel(id)}
							onpause={(id: string) => void queue.pause(id)}
							onresume={(id: string) => void queue.resume(id)}
							onretry={(id) => queue.retry(id)}
							onfirst={(id) => queue.first(id)}
							onanyway={(id) => queue.anyway(id)}
							onremove={(id: string) => void removeOne(id)}
							onopen={(assetId: string) => openAsset(assetId)}
							oncookies={(site: string) => openCookies(site, item.id)}
							narrow={stacked.yes}
							phone={narrow.yes}
						/>
					{/snippet}
				</DataRows>
			</div>
		{/key}
	{/if}

	{#if !selection.isEmpty}
		<ActionBar count={selection.count} noun="download" onclear={() => selection.clear()}>
			{#snippet actions()}
				<VerbButtons ids={pickedIds} verbs={shape.named} />
			{/snippet}
			{#snippet overflow()}
				<VerbMore ids={pickedIds} verbs={shape.rest} noun="download" />
			{/snippet}
		</ActionBar>
	{/if}

	<ConfirmDialog
		bind:open={confirmCancel}
		title={picked.length === 1
			? 'Cancel this download?'
			: `Cancel ${counted(picked.length)} downloads?`}
		consequence="This deletes the part that already downloaded. The link stays in the list, so you can try again."
		confirmLabel={picked.length === 1 ? 'Cancel download' : 'Cancel downloads'}
		cancelLabel="Keep downloading"
		onconfirm={() => void overPicked((id) => queue.cancel(id))}
	/>

	<CookiesSheet
		bind:open={cookiesOpen}
		site={cookiesSite}
		retry={cookiesRetry}
		onsaved={() => {
			void connections.load();
			void queue.refresh();
		}}
	/>
</PageFrame>

{#snippet pagerFooter()}
	<Pager
		offset={queue.offset}
		shown={queue.shown.length}
		total={queue.matched}
		noun="downloads"
		onfirst={() => void queue.turn(0)}
		onprevious={() => void queue.turn(queue.offset - PAGE)}
		onnext={() => void queue.turn(queue.offset + PAGE)}
		onlast={() => void queue.turn(lastPage)}
		onjump={(position: number) => void queue.turn(position - 1)}
	/>
{/snippet}

<style>
	.head-acts {
		display: contents;
	}

	.head-acts.phone {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
		inline-size: 100%;
	}

	.rows-held {
		display: contents;
	}

	.act-slot {
		display: contents;
	}

	.verb-unread {
		display: inline-block;
		inline-size: calc(3.5 * var(--space-12));
		block-size: var(--control-height);
	}

	.narrowing {
		display: flex;
		align-items: center;
		justify-content: space-between;
		flex-wrap: wrap;
		gap: var(--space-4);
	}

	.strip {
		margin-block: var(--space-4) var(--space-3);
	}

	.narrowing :global(.find) {
		inline-size: min(220px, 100%);
	}
</style>
