<script lang="ts">
	/* DRESSED BY: .item, .ui-menu (the shared ContextMenu and ContextMenuItem style the rows and the */

	import { onMount, untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import ActionBar from '$lib/components/common/ActionBar.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import SharingMark from '$lib/components/common/SharingMark.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import Tree from '$lib/components/common/Tree.svelte';
	import VerbButtons from '$lib/components/common/VerbButtons.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import VerbMore from '$lib/components/common/VerbMore.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { TileGesture } from '$lib/components/common/tile-gesture.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import FolderSheets from '$lib/library/FolderSheets.svelte';
	import {
		askForFolders,
		enrichVerb,
		folderMarks,
		folderMenuParts,
		folderVerbs,
		pickedFolderVerbs,
		refusedOf,
		scanVerb
	} from '$lib/library/folder-verbs';
	import {
		actsOn,
		enrichFolders,
		foldersSaid,
		hideFoldersWith,
		keepFoldersFromSwaps,
		keepFoldersLocal,
		scanFolders,
		sharedPlace,
		type PickedAt,
		type Settled
	} from '$lib/library/folders-picked';
	import { session } from '$lib/shell/session.svelte';
	import { barShape, menuGroups, type Verb } from '$lib/components/common/verbs';
	import { TILE_ID } from '$lib/components/common/tile-gesture.svelte';
	import { keepTextStill, pickKeys } from '$lib/library/pick-keys';
	import { on } from 'svelte/events';
	import Icon from '$lib/components/Icon.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { Library, type Root } from '$lib/library/library.svelte';
	import PathText from '$lib/components/PathText.svelte';
	import type { FolderNode } from '$lib/library/tree';
	import {
		arrivals,
		reloadOnLibraryChange,
		settingChanges,
		WalkingPace,
		whenChanged
	} from '$lib/library/changes.svelte';
	import { Picker } from '$lib/library/picker.svelte';
	import { fetchSettings, saveSettings, type SettingEntry } from '$lib/settings-ui/settings';
	import { thing, type ToastPiece } from '$lib/components/common/toast-pieces';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { setFolderVault, setHidden } from '$lib/library/hiding';
	import { vault } from '$lib/shell/vault.svelte';
	import SettingGroup from '$lib/settings-ui/SettingGroup.svelte';
	import SettingRow from '$lib/settings-ui/SettingRow.svelte';
	import StorageFolders from '$lib/settings-ui/StorageFolders.svelte';
	import AddFolder from '$lib/library/AddFolder.svelte';
	import DownloadFolderOffer from '$lib/library/DownloadFolderOffer.svelte';
	import { Grants } from '$lib/library/grants-state.svelte';
	import { enrichFolder } from '$lib/entity/enrich-many.svelte';
	import ChangeLocation from '$lib/library/ChangeLocation.svelte';
	import MoveRules from '$lib/library/MoveRules.svelte';
	import ImportingFolders from '$lib/settings-ui/ImportingFolders.svelte';
	import { COPY as FOLDER_IMPORT } from '$lib/settings-ui/ImportingFolders.search';
	import { oneFolder } from '$lib/library/change-location.svelte';
	import { COPY, FOLDERS_LEDE } from '$lib/settings-ui/Library.search';
	import PaneLede from '$lib/settings-ui/PaneLede.svelte';

	const opened = new SvelteSet<string>();

	function openOut(id: string) {
		if (opened.has(id)) opened.delete(id);
		else opened.add(id);
	}

	const library = new Library();
	const picker = new Picker();
	const grants = new Grants();
	grants.follow();

	let removing = $state<Root | null>(null);
	let removeOpen = $state(false);

	reloadOnLibraryChange(() => library.load());

	whenChanged(
		arrivals,
		new WalkingPace(() =>
			library.roots.some((root) => root.scanning && opened.has(root.id))
				? library.load()
				: undefined
		)
	);

	const STILL_SCANNING =
		'Sift is still scanning this folder. Its subfolders appear here as Sift finds them.';
	const NOTHING_INSIDE = "This folder doesn't have any subfolders.";

	let relocating = $state(false);
	let relocateFrom = $state('');
	let relocatePicked = $state<string[]>([]);

	function askWhereItMoved(root: Root) {
		({ from: relocateFrom, picked: relocatePicked } = oneFolder(root));
		relocating = true;
	}

	onMount(() => void library.load());

	function localLabel(machine: string | null | undefined): string {
		return machine ? `On ${machine}` : 'On a disk in the computer running Sift';
	}

	function askToRemove(root: Root) {
		removing = root;
		removeOpen = true;
	}

	async function confirmRemove() {
		if (removing) await library.removeRoot(removing);
		removing = null;
	}

	const selection = new Selection();

	function drawn(): string[] {
		const walk = (nodes: FolderNode[]): string[] =>
			nodes.flatMap((node) => [node.id, ...walk(node.children ?? [])]);
		return walk(library.tree);
	}

	let folderList = $state<HTMLElement | null>(null);
	function onScreen(): string[] {
		if (!folderList) return drawn();
		return [...folderList.querySelectorAll(`[${TILE_ID}]`)].flatMap(
			(row) => row.getAttribute(TILE_ID) ?? []
		);
	}

	const gesture = new TileGesture(selection, onScreen);

	function targets(id: string): string[] {
		return actsOn(selection, id, drawn());
	}

	const pickedAt: PickedAt = {
		parentOf: (id) => library.folder(id)?.parent_id,
		nameOf: (id) => library.folder(id)?.name ?? 'A folder',
		placeOf: (id) => {
			const folder = library.folder(id);
			return folder && { rootId: folder.root_id, top: folder.parent_id === null };
		}
	};

	function rootOfTop(id: string): Root | undefined {
		const folder = library.folder(id);
		if (!folder || folder.parent_id !== null) return undefined;
		return library.roots.find((root) => root.id === folder.root_id);
	}

	function reread(pressed: Promise<Settled>) {
		void pressed.then(() => library.load());
	}

	function pickedVerbs(ids: string[]): Verb[] {
		const every = (has: (id: string) => boolean) => ids.length > 0 && ids.every(has);
		const verbs = pickedFolderVerbs({
			isAdmin: session.isAdmin,
			ids,
			hidden: every((id) => hiddenFolders.has(id)),
			keptLocal: every((id) => library.folder(id)?.keep_local === true),
			keptFromSwaps: every((id) => library.folder(id)?.keep_from_swaps === true),
			handlers: {
				enrich: (on) => void enrichFolders(on, pickedAt),
				scan: (on) => void scanFolders(on, pickedAt),
				hide: (on, hidden) => void hideFolders(on, hidden),
				share: session.isAdmin ? shareFolders : undefined,
				ask: (on) => askForFolders(on.flatMap((id) => library.folder(id) ?? [])),
				keepLocal: (on, kept) => reread(keepFoldersLocal(on, kept, pickedAt)),
				keepFromSwaps: (on, kept) => reread(keepFoldersFromSwaps(on, kept, pickedAt))
			}
		});
		const place = sharedPlace(ids.map((id) => rootOfTop(id)?.path));
		if (place !== null && library.canManage) {
			verbs.push({
				id: 'moved',
				label: COPY.name,
				icon: 'drive_file_move',
				group: 'change',
				run: () => {
					relocateFrom = place;
					relocatePicked = ids.flatMap((id) => rootOfTop(id)?.id ?? []);
					relocating = true;
				}
			});
		}
		return verbs;
	}

	const pickedNow = (root: Root): boolean => {
		const top = topFolders.get(root.id);
		return top !== undefined && selection.has(top.id);
	};
	const severalAt = (root: Root): boolean => pickedNow(root) && selection.count > 1;

	function pressRoot(root: Root, event: MouseEvent | KeyboardEvent) {
		const top = topFolders.get(root.id);
		if (top && gesture.handled(top.id, event)) return;
		openOut(root.id);
	}

	const barOn = $derived(selection.ordered(drawn()));
	const shape = $derived(barShape(pickedVerbs(barOn)));

	const pickKeyed = pickKeys(gesture, () => folderList);
	function letGo(event: KeyboardEvent) {
		pickKeyed(event);
	}

	$effect(() => {
		const here = drawn();
		untrack(() => selection.retain(here));
	});

	function shareFolders(ids: string[]) {
		sheets?.share(
			ids
				.map((id) => library.folder(id))
				.filter((folder): folder is NonNullable<ReturnType<typeof library.folder>> => !!folder)
		);
	}

	function folderPiece(id: string): ToastPiece | undefined {
		const name = library.folder(id)?.name;
		return name ? thing('folder', id, name) : undefined;
	}

	async function hideFolders(ids: string[], wanted: boolean) {
		const moved = await setHidden(ids, wanted, {
			noun: 'folder',
			named: folderPiece,
			stays: vault.unlocked,
			set: setFolderVault,
			setMany: hideFoldersWith(setFolderVault, pickedAt)
		});
		selection.clear();
		if (moved.length > 0) await library.load();
	}

	let sheets = $state<FolderSheets | null>(null);

	let importing = $state<ImportingFolders | null>(null);

	function askToShare(id: string, name: string) {
		sheets?.share([{ id, name }]);
	}

	function treeParts(id: string, name: string): Verb[][] {
		const on = targets(id);
		if (on.length > 1) return menuGroups(pickedVerbs(on));
		const handlers = {
			hide: (hidden: boolean) => void hideFolder(id, hidden),
			share: () => askToShare(id, name),
			ask: () => askForFolders([{ id, name }])
		};
		const marks = folderMarks(library.folder(id) ?? { id }, () => void library.load());
		const context = { isAdmin: session.isAdmin, hidden: hiddenFolders.has(id), handlers };
		const scan = scanVerb(
			'Scan this folder',
			() => void library.rescanFolder(rootOfFolder.get(id), id, name)
		);
		const enrich = enrichVerb('Auto-enrich this folder', () => void enrichFolder(id, name));
		const own = session.isAdmin ? [enrich, scan] : [scan];
		return menuGroups([...own, ...folderMenuParts(context, marks).flat()]);
	}

	function insideRoot(rootId: string): FolderNode[] {
		const top = topFolders.get(rootId);
		if (!top) return [];
		return library.tree.find((node) => node.id === top.id)?.children ?? [];
	}

	const rootOfFolder = $derived(
		new Map(library.folders.map((folder) => [folder.id, folder.root_id]))
	);

	const NAS_SAYS = {
		here: 'On a network drive',
		asking: 'On a network drive. Sift is checking the connection.',
		silent:
			"Sift can't connect to this drive. It keeps the folder's details and tries again automatically.",
		missing:
			"The drive is connected, but the folder isn't on it anymore. If you moved the folder, use Change location."
	} as const;

	function nasSays(root: Root): string {
		if (root.reachable == null) return NAS_SAYS.asking;
		if (root.reachable) return NAS_SAYS.here;
		return root.presence === 'missing' ? NAS_SAYS.missing : NAS_SAYS.silent;
	}

	function rootVerbs(root: Root): Verb[] {
		const verbs: Verb[] = [];
		verbs.push(
			scanVerb('Scan now', () => void library.rescan(root, { scanOnly: true }), 'split_scene')
		);
		verbs.push({
			id: 'import-settings',
			label: FOLDER_IMPORT.menu,
			icon: 'edit',
			group: 'change',
			run: () => void importing?.editRoot(root.id)
		});
		verbs.push({
			id: 'moved',
			label: COPY.name,
			icon: 'drive_file_move',
			group: 'change',
			run: () => askWhereItMoved(root)
		});
		const folder = topFolders.get(root.id);
		if (session.isAdmin && folder) {
			verbs.push(
				enrichVerb('Auto-enrich this folder', () => void enrichFolder(folder.id, root.name))
			);
			const marks = folderMarks(folder, () => void library.load());
			verbs.push(
				...folderVerbs({
					isAdmin: session.isAdmin,
					hidden: hiddenFolders.has(folder.id),
					shareLabel: 'Edit sharing',
					keptLocal: marks.keptLocal,
					keptFromSwaps: marks.keptFromSwaps,
					handlers: {
						hide: (hidden) => void hideFolder(folder.id, hidden),
						share: () => askToShare(folder.id, root.name),
						keepLocal: marks.keepLocal,
						keepFromSwaps: marks.keepFromSwaps
					}
				})
			);
		}
		verbs.push({
			id: 'remove',
			label: 'Remove',
			icon: 'delete',
			filled: true,
			destructive: true,
			run: () => askToRemove(root)
		});
		return verbs.map((verb) => ({ ...verb, disabled: library.busy }));
	}

	const noFolders = $derived(
		!library.loading && library.roots.length === 0 && !library.hiddenLeftOut
	);

	const topFolders = $derived(
		new Map(
			library.folders
				.filter((folder) => folder.parent_id === null)
				.map((folder) => [folder.root_id, folder])
		)
	);

	const hiddenFolders = $derived(
		new Set(library.folders.filter((folder) => folder.hidden).map((folder) => folder.id))
	);

	const PREFERENCES_SECTION = 'Library';
	let preferences = $state<SettingEntry[]>([]);

	onMount(() => {
		void loadPreferences();
	});

	whenChanged(settingChanges, () => void loadPreferences());

	async function loadPreferences() {
		try {
			const sections = await fetchSettings();
			const section = sections.find((one) => one.name === PREFERENCES_SECTION);
			preferences = section?.settings ?? [];
		} catch {
			preferences = [];
		}
	}

	async function savePreference(key: string, value: unknown) {
		const previous = preferences;
		preferences = preferences.map((one) => (one.key === key ? { ...one, value } : one));
		try {
			await saveSettings({ [key]: value });
		} catch (error) {
			preferences = previous;
			toasts.show("Sift couldn't save the setting", { tone: 'error', failure: error });
		}
	}

	async function hideFolder(id: string, hide: boolean) {
		const moved = await setHidden([id], hide, {
			noun: 'folder',
			named: folderPiece,
			stays: vault.unlocked,
			set: setFolderVault
		});
		if (moved.length > 0) await library.load();
	}
</script>

<svelte:head><title>Library - Sift</title></svelte:head>

<PaneLede text={FOLDERS_LEDE} />

<DownloadFolderOffer {library} />

{#if library.failed}
	<Problem message={library.failed} />
{:else}
	{#if library.canManage || (library.loading && session.isAdmin)}
		<section
			aria-label="Your folders"
			bind:this={folderList}
			class:picking={selection.count > 0}
			{@attach (node) => on(node, 'mousedown', keepTextStill)}
		>
			{#if noFolders}
				<Empty scope="page" icon="folder" title="No folders yet">
					Add a folder to import its photos and videos.
					{#snippet action()}<AddFolder {library} {grants} {picker} offer />{/snippet}
				</Empty>
			{:else}
				<div class="add-folder">
					<AddFolder {library} {grants} {picker} />
				</div>
				{#if library.loading}
					<Loading scope="part">
						<RowSkeleton rows={3} edges fine lead="mark" ends={['mark', 'press']} />
					</Loading>
				{:else}
					<DataRows
						items={library.roots}
						key={(root: Root) => root.id}
						label="Library folders"
						edges
					>
						{#snippet row(root: Root)}
							{@const top = topFolders.get(root.id)}
							{@const several = severalAt(root)}
							{@const on = several && top ? targets(top.id) : [root.id]}
							<DataRow
								verbs={several ? pickedVerbs(on) : rootVerbs(root)}
								ids={on}
								menuLabel={several ? `More for ${foldersSaid(on.length)}` : `More for ${root.name}`}
								menuHeading={several ? foldersSaid(on.length) : undefined}
								selected={pickedNow(root)}
								label={pickedNow(root) ? `${root.name}, selected` : root.name}
								onpress={(event) => pressRoot(root, event)}
								expanded={opened.has(root.id)}
								ontoggle={() => openOut(root.id)}
								toggleLabel="what is inside {root.name}"
							>
								{#snippet expansion()}
									{#if opened.has(root.id)}
										<div class="inside">
											{#if insideRoot(root.id).length === 0}
												<Empty scope="block">
													{root.scanning ? STILL_SCANNING : NOTHING_INSIDE}
												</Empty>
											{:else}
												<Tree
													nodes={insideRoot(root.id)}
													label="Folders in {root.name}"
													rowMenu={session.isAdmin ? folderMenu : undefined}
													onsharing={session.isAdmin ? askToShare : undefined}
													{selection}
													{gesture}
												/>
											{/if}
										</div>
									{/if}
								{/snippet}

								<span
									class="subject"
									data-tile-id={top?.id}
									role="presentation"
									onpointerdown={(event) => top && gesture.pressStart(top.id, event)}
									onpointerup={() => gesture.pressEnd()}
									onpointerleave={() => gesture.pressEnd()}
									onpointercancel={() => gesture.pressEnd()}
								>
									<Icon name="folder" />
									<span class="titles">
										<span class="name">
											<span class="name-words">{root.name}</span>
											<SharingMark
												what="folder"
												shared={root.shared}
												restricted={root.restricted}
												shared_here={root.shared_here}
												restricted_here={root.restricted_here}
												guests_off={root.guests_off}
												hidden={root.vault}
												refused={topFolders.has(root.id)
													? refusedOf(topFolders.get(root.id)!)
													: undefined}
												onopen={session.isAdmin && topFolders.has(root.id)
													? () => askToShare(topFolders.get(root.id)!.id, root.name)
													: undefined}
											/>
										</span>
										<span class="kind"><PathText path={root.path} /></span>
									</span>
								</span>

								{#snippet trailing()}
									<span class="marks">
										{#if root.cannot_write}
											<Tooltip label={root.cannot_write}>
												<span class="badge down" role="img" aria-label={root.cannot_write}>
													<Icon name="warning" size={14} />
												</span>
											</Tooltip>
										{/if}
										{#if root.kind === 'nas'}
											<Tooltip label={nasSays(root)}>
												<span
													class="badge"
													class:local={root.reachable == null}
													class:down={root.reachable === false}
													role="img"
													aria-label={nasSays(root)}
												>
													<Icon name="lan" size={14} />
												</span>
											</Tooltip>
										{:else if root.reachable === false}
											<Tooltip
												label="Sift can't find this folder. Check that its drive is connected."
											>
												<span
													class="badge down"
													role="img"
													aria-label="Sift can't find this folder. Check that its drive is connected."
												>
													<Icon name="warning" size={14} />
												</span>
											</Tooltip>
										{:else}
											<Tooltip label={localLabel(root.machine)}>
												<span class="badge local" role="img" aria-label={localLabel(root.machine)}>
													<Icon name="hard_disk" size={14} />
												</span>
											</Tooltip>
										{/if}
									</span>
								{/snippet}
							</DataRow>
						{/snippet}
					</DataRows>
					{#if library.hiddenLeftOut}
						<p class="left-out">
							Some folders aren't shown because Hidden is locked. Unlock Hidden to see all of your
							folders.
						</p>
					{/if}
				{/if}
			{/if}
		</section>
		{#if !noFolders}
			<MoveRules />
			<ImportingFolders bind:this={importing} />
		{/if}
	{/if}

	{#if preferences.length > 0}
		<SettingGroup>
			{#each preferences as entry (entry.key)}
				<SettingRow
					{entry}
					value={entry.value}
					onchange={(next: unknown) => void savePreference(entry.key, next)}
				/>
			{/each}
		</SettingGroup>
	{/if}
{/if}

<StorageFolders />

{#snippet folderMenu(id: string, name: string)}
	{@const on = targets(id)}
	{#each treeParts(id, name) as part, at (part[0].id)}
		<ContextMenuGroup
			label={on.length > 1 && at === 0 ? foldersSaid(on.length) : undefined}
			heading={on.length > 1 && at === 0}
		>
			<VerbMenuItems verbs={part} ids={on} />
		</ContextMenuGroup>
	{/each}
{/snippet}

<svelte:document onkeydown={letGo} />

<ActionBar count={selection.count} noun="folder" onclear={() => selection.clear()}>
	{#snippet actions()}
		<VerbButtons ids={barOn} verbs={shape.named} />
	{/snippet}
	{#snippet overflow()}
		<VerbMore ids={barOn} verbs={shape.rest} noun="folder" door={shape.door} />
	{/snippet}
</ActionBar>

<FolderSheets bind:this={sheets} onapplied={() => selection.clear()} />

<ChangeLocation
	bind:open={relocating}
	from={relocateFrom}
	picked={relocatePicked}
	{library}
	onchanged={() => void library.load()}
/>

<ConfirmDialog
	bind:open={removeOpen}
	title={removing ? `Remove ${removing.name} from Sift?` : 'Remove this folder?'}
	consequence="This removes the folder's files from your library but doesn't delete them from your disk. If you add the folder back within 30 days, its files keep their Tags, People and ratings."
	more="Files you hid or restricted stay hidden or restricted if you add the folder back. You need to share files with guests again."
	confirmLabel="Remove"
	destructive={false}
	onconfirm={confirmRemove}
/>

<style>
	section {
		margin-block-end: var(--space-8);
	}

	section.picking {
		user-select: none;
	}

	.left-out {
		margin: var(--space-3) 0 0;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.subject {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		min-inline-size: 0;
	}

	.inside {
		margin-inline-start: var(--space-6);
		margin-block-end: var(--space-3);
		padding-inline-start: var(--space-3);
		border-inline-start: 1px solid var(--sift-line);
	}

	.titles {
		display: flex;
		flex-direction: column;
		min-inline-size: 0;
	}

	.name {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
		font: var(--text-body);
		color: var(--sift-ink);
	}

	.name-words,
	.kind {
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.name-words {
		min-inline-size: 0;
	}

	.kind {
		font: var(--text-micro);
		color: var(--sift-ink-3);
	}

	.marks {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.add-folder {
		margin-block-end: var(--space-4);
	}

	.badge {
		display: inline-flex;
		align-items: center;
		justify-content: center;
		inline-size: var(--space-6);
		block-size: var(--space-6);
		border-radius: var(--radius-full);
		background: var(--sift-ok-bg);
		color: var(--sift-ok);
	}

	.badge.local {
		background: var(--sift-surface-4);
		color: var(--sift-ink-2);
	}

	.badge.down {
		background: var(--sift-bad-bg);
		color: var(--sift-bad-text);
	}
</style>
