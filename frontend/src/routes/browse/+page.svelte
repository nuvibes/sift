<script lang="ts">
	/* WHY NO HOVER: the one hover rule here dresses the SHARED button, whose motion is its own: it transitions its background over --dur-instant for every tone. */
	import { onMount, untrack } from 'svelte';
	import { ANCHOR } from '$lib/grid/anchor';
	import { bareWord, cleared, emptyFolderSays, filteredBy, questionIn } from './question';
	import { clearWallSays, emptyWallSays } from '$lib/components/shell/wall-words';
	import { page } from '$app/state';
	import { goto } from '$app/navigation';
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import FolderExplorer, { type FolderView } from '$lib/library/FolderExplorer.svelte';
	import FolderGround from '$lib/library/FolderGround.svelte';
	import { directContents } from '$lib/library/direct';
	import Button from '$lib/components/common/Button.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import SplitButton from '$lib/components/common/SplitButton.svelte';
	import { fetchSettings } from '$lib/settings-ui/settings';
	import {
		libraryChanges,
		settingChanges,
		WalkingPace,
		whenChanged
	} from '$lib/library/changes.svelte';
	import { recordOf } from '$lib/jobs/rows-of-task';
	import { pressTask, taskList, type At } from '$lib/jobs/tasks.svelte';
	import { imports } from '$lib/library/imports.svelte';
	import { scanSays } from './scan-says';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import EntityBand from '$lib/components/EntityBand.svelte';
	import RecapLine from '$lib/components/insights/RecapLine.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import { nothingYet } from '$lib/shell/nothing-yet';
	import { session } from '$lib/shell/session.svelte';
	import { guide } from '$lib/tips/guide.svelte';
	import { isNewLibrary } from '$lib/tips/tours';
	import { Library } from '$lib/library/library.svelte';
	import { benchmarkRun } from '$lib/shell/toasts-benchmark.svelte';
	import AddFolder from '$lib/library/AddFolder.svelte';
	import DownloadFolderOffer from '$lib/library/DownloadFolderOffer.svelte';
	import ModelsOffer from '$lib/library/ModelsOffer.svelte';
	import PerformanceHeld from '$lib/settings-ui/PerformanceHeld.svelte';
	import { Grants } from '$lib/library/grants-state.svelte';
	import { Picker } from '$lib/library/picker.svelte';
	import { screenBar } from '$lib/components/shell/screen-bar.svelte';
	import { folderOrders, FOLDERS_DEFAULT_SORT } from '$lib/grid/sort-state.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { momentary } from '$lib/tips/greyed';

	const EXPLORER = 'folders';

	const query = $derived(questionIn(page.url.searchParams, [EXPLORER]));

	const exploring = $derived(page.url.searchParams.get(EXPLORER));
	const openFolder = $derived(exploring === null || exploring === '1' ? null : exploring);

	let insideThisOne = $state<string[]>([]);

	const inFolder = $derived<Record<string, string>>(
		openFolder === null ? {} : directContents({ ...query, in: openFolder })
	);

	let explorer = $state<FolderExplorer | null>(null);

	let view = $state<FolderView>('list');

	let folderSort = $state<string>(FOLDERS_DEFAULT_SORT);

	const mine = Symbol('folder-view');

	$effect(() => {
		if (exploring === null || openFolder !== null) return;
		screenBar.publish(mine, {
			filterable: "You can't filter folders. Open a folder to filter its files.",
			resizable: true,
			playable: "You can't play a folder",
			sorts: folderOrders(session.isAdmin),
			sort: folderSort,
			onSort: (next) => (folderSort = next)
		});
	});

	$effect(() => () => screenBar.release(mine));

	let folderCount = $state<number | undefined>(undefined);

	const library = new Library();
	let scanning = $state(false);
	const SCAN_TASK = 'scan';

	const grants = new Grants();
	const picker = new Picker();

	const FACES_KEY = 'faces.enabled';
	let facesOn = $state<boolean | null>(null);

	async function readFaces() {
		try {
			const every = (await fetchSettings()).flatMap((section) => section.settings ?? []);
			const found = every.find((one) => one.key === FACES_KEY);
			if (found && typeof found.value === 'boolean') facesOn = found.value;
		} catch {}
	}

	let modelsSettled = $state(false);
	$effect(() => {
		if (modelsSettled && isNewLibrary(library)) void guide.offer('tour.first_run');
	});

	onMount(() => {
		void library.load();
		if (session.isAdmin) void readFaces();
	});
	whenChanged(settingChanges, () => {
		if (session.isAdmin) void readFaces();
	});

	async function scanEverything(at: At) {
		if (scanning) return;
		scanning = true;
		try {
			await pressTask(SCAN_TASK, at);
		} finally {
			scanning = false;
		}
	}

	function explore(folderId: string | null) {
		const address = new URL(page.url.href);
		address.searchParams.set(EXPLORER, folderId ?? '1');
		if (folderId !== openFolder) address.searchParams.delete(ANCHOR);
		void goto(`${address.pathname}${address.search}`, { reset: false });
	}

	function closeExplorer() {
		const address = new URL(page.url.href);
		address.searchParams.delete(EXPLORER);
		void goto(`${address.pathname}${address.search}`, { reset: false });
	}

	let trail = $state<{ id: string; name: string }[]>([]);
	const crumbs = $derived<Crumb[]>([
		{ label: 'Your folders', href: `${page.url.pathname}?${EXPLORER}=1` },
		...trail.map((step) => ({
			label: step.name,
			href: `${page.url.pathname}?${EXPLORER}=${encodeURIComponent(step.id)}`
		}))
	]);

	const typedWords = $derived((query.q ?? '').trim());
	const filters = $derived(filteredBy(query));
	const filtered = $derived(typedWords !== '' || filters);
	const clearedTo = $derived.by(() => {
		const kept = `${cleared(page.url.searchParams, { words: typedWords !== '', filters }, [EXPLORER])}`;
		return kept ? `/browse?${kept}` : '/browse';
	});

	const unread = $derived(!filtered && library.roots.length > 0);
	const held = $derived(unread ? benchmarkRun.held : null);
	let nothingFound = $state(false);
	const readFolders = () =>
		session.isAdmin && nothingFound && !library.loading ? library.load() : undefined;
	$effect(() => {
		if (nothingFound) void untrack(readFolders);
	});
	whenChanged(libraryChanges, new WalkingPace(readFolders));
	const asksOfScan = $derived(phoneWidth.yes && session.isAdmin && unread && nothingFound);
	$effect(() => {
		if (!asksOfScan) return;
		void taskList.ensure();
		return imports.drawsTasks().done;
	});
	const scan = $derived(
		asksOfScan ? scanSays(recordOf(taskList.row(SCAN_TASK), imports.tasks)) : null
	);
	const scanUnread = $derived(
		asksOfScan &&
			(taskList.view === null || (imports.tasks === null && !imports.problem)) &&
			!taskList.failed
	);
	const folderless = $derived(
		!filtered && library.canManage && library.roots.length === 0 && !library.hiddenLeftOut
	);

	const word = $derived(bareWord(query));
	const bare = $derived(word !== '');
</script>

<svelte:head><title>Browse</title></svelte:head>

{#if exploring !== null}
	{#if openFolder === null}
		<PageFrame fillBody {crumbs}>
			{#snippet header()}
				<PageHeader
					title="Browse"
					icon="browse"
					count={folderCount}
					beside={backToTiles}
					controls={folderTools}
				/>
			{/snippet}
			<FolderExplorer
				bind:this={explorer}
				here={null}
				{view}
				sort={folderSort}
				whole
				onmove={(folderId) => explore(folderId)}
				ontrail={(steps) => (trail = steps)}
				oncount={(total) => (folderCount = total)}
			/>
		</PageFrame>
	{:else}
		<AssetGrid
			query={inFolder}
			icon="browse"
			title="Browse"
			{crumbs}
			beside={backToTiles}
			tools={folderTools}
			background={folderGround}
			empty={emptyFolderSays(typedWords, filters, insideThisOne.length > 0)}
			emptyAction={filtered ? clearSearch : undefined}
		>
			{#snippet beneath()}
				<FolderExplorer
					bind:this={explorer}
					here={openFolder}
					{view}
					onmove={(folderId) => explore(folderId)}
					ontrail={(steps) => (trail = steps)}
					onlisted={(ids) => (insideThisOne = ids)}
				/>
			{/snippet}
		</AssetGrid>
	{/if}

	{#snippet backToTiles()}
		<Tooltip label="Back to tiles">
			<Button
				tone="ghost"
				class="folders"
				icon="folder"
				iconFilled
				aria-label="Back to tiles"
				pressed
				onclick={closeExplorer}
			/>
		</Tooltip>
	{/snippet}

	{#snippet folderGround()}
		<FolderGround
			onnew={() => explorer?.newFolder()}
			onproperties={() => explorer?.showProperties()}
			marks={explorer?.groundMarks()}
		/>
	{/snippet}

	{#snippet folderTools()}
		{#if session.isAdmin}
			<Tooltip label="Create folder">
				<Button
					tone="ghost"
					class="new-folder"
					icon="create_new_folder"
					aria-label="Create folder"
					onclick={() => explorer?.newFolder()}
				/>
			</Tooltip>
		{/if}
		<div class="views" role="group" aria-label="How to show the folders">
			<Tooltip label="Show folders as a list">
				<Button
					tone="ghost"
					icon="menu"
					aria-label="Show folders as a list"
					pressed={view === 'list'}
					onclick={() => (view = 'list')}
				/>
			</Tooltip>
			<Tooltip label="Show folders as columns">
				<Button
					tone="ghost"
					icon="view_column"
					aria-label="Show folders as columns"
					pressed={view === 'columns'}
					onclick={() => (view = 'columns')}
				/>
			</Tooltip>
			<Tooltip label="Show folders as tiles">
				<Button
					tone="ghost"
					icon="grid_view"
					aria-label="Show folders as tiles"
					pressed={view === 'thumbs'}
					onclick={() => (view = 'thumbs')}
				/>
			</Tooltip>
		</div>
	{/snippet}
{:else}
	<DownloadFolderOffer {library} />

	{#if !library.loading}
		<ModelsOffer
			placed="browse"
			fresh={library.roots.length === 0 && !library.hiddenLeftOut}
			bind:settled={modelsSettled}
		/>
	{/if}

	{#snippet named()}<EntityBand {word} />{/snippet}
	{#if filtered && bare && !phoneWidth.sideways}{@render named()}{/if}

	<AssetGrid
		{query}
		oncount={(total) => (nothingFound = total === 0)}
		icon="browse"
		title="Browse"
		above={filtered && bare && phoneWidth.sideways ? named : undefined}
		empty={held
			? held
			: unread
				? (scan?.says ?? "Sift hasn't scanned your folders yet.")
				: filtered
					? emptyWallSays('files', typedWords, filters, 'No matches.')
					: folderless
						? "You haven't added any folders yet."
						: nothingYet(session.isAdmin)}
		emptyAction={held
			? benchmarkWait
			: unread
				? scanNow
				: filtered
					? clearSearch
					: folderless
						? addFirstFolder
						: undefined}
	>
		{#snippet notice()}
			<RecapLine />
		{/snippet}
		{#snippet beside()}
			<Tooltip label="Show folders">
				<Button
					tone="ghost"
					class="folders"
					icon="folder"
					iconFilled
					aria-label="Show folders"
					onclick={() => explore(null)}
				/>
			</Tooltip>
		{/snippet}
	</AssetGrid>
{/if}

{#snippet clearSearch()}
	<Button onclick={() => void goto(clearedTo)}>{clearWallSays(typedWords, filters)}</Button>
{/snippet}

{#snippet addFirstFolder()}
	<div class="scan-now">
		<AddFolder {library} {grants} {picker} offer />
	</div>
{/snippet}

{#snippet benchmarkWait()}
	<PerformanceHeld />
{/snippet}

{#snippet scanNow()}
	{#if scan}
		<p class="scan-note">
			{scan?.follow}
			<SettingLink section="tasks">Settings > Tasks and Activity</SettingLink>.
		</p>
	{:else if !scanUnread}
		<div class="scan-now">
			<SplitButton
				tone="primary"
				icon="play_arrow"
				disabled={momentary(scanning)}
				aria-busy={scanning}
				onclick={() => void scanEverything('now')}
				trailingIcon="schedule"
				trailingLabel="Run during quiet hours"
				ontrailing={() => void scanEverything('quiet')}
			>
				Scan now
			</SplitButton>
			<p class="scan-note">
				Scan your folders so your photos and videos appear in Sift. A large library can take hours,
				and the computer running Sift may be slower during that time. To wait, click Run during
				quiet hours. You can change the hours in
				<SettingLink section="tasks" setting="tasks.quiet-hours">
					Settings > Tasks and Activity
				</SettingLink>.
			</p>
			{#if facesOn === false}
				<p class="scan-note">
					To find the People in your files, turn on Use facial recognition in
					<SettingLink section="tasks" setting={FACES_KEY}>
						Settings > Tasks and Activity > Import tasks
					</SettingLink>. Sift then shows you how to download the models.
				</p>
			{/if}
		</div>
	{/if}
{/snippet}

<style>
	:global(.btn.new-folder:hover:not(:disabled)) {
		color: var(--sift-folder);
	}

	:global(.btn.new-folder:hover:not(:disabled) .icon) {
		font-variation-settings: 'FILL' 1;
	}

	.scan-now {
		display: flex;
		flex-direction: column;
		align-items: center;
		gap: var(--space-3);
		margin-block-start: var(--space-3);
	}

	.scan-note {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		max-inline-size: 60ch;
		text-align: center;
	}

	.views {
		display: flex;
		gap: var(--space-1);
	}

	:global(.btn.folders) {
		color: var(--sift-folder);
	}

	:global(.btn.folders.folders:hover:not(:disabled)) {
		background: var(--sift-surface-3);
		color: var(--sift-folder);
	}
</style>
