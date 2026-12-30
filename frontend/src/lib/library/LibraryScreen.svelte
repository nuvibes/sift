<script lang="ts">
	/* DRESSED BY: .item, .ui-menu (the shared ContextMenu and ContextMenuItem style the rows and the
	   surface this file hands them, with `:global` from their own files). */

	import { onMount, untrack } from 'svelte';
	import { SvelteSet } from 'svelte/reactivity';
	import {
		ActionBar,
		ConfirmDialog,
		DataRow,
		DataRows,
		Empty,
		Problem,
		Select,
		Selection,
		SharingMark,
		Loading,
		RowSkeleton,
		TileGesture,
		Tree,
		VerbButtons,
		VerbMenuItems,
		VerbMore
	} from '$lib/components/common';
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

	/* The library: where your files are, and what is in them. */

	/* Which library folders are opened out, by root id. */
	const opened = new SvelteSet<string>();

	/** Open a library folder out, or shut it. What the arrow at the head of the row does, and what
	 *  a press anywhere else on the row does with it. */
	function openOut(id: string) {
		if (opened.has(id)) opened.delete(id);
		else opened.add(id);
	}

	/* A press on a folder OPENS IT OUT: the root rows here and the subfolders in the tree alike. */

	const library = new Library();
	const picker = new Picker();
	const grants = new Grants();
	grants.follow();

	/* The Add button is always offered here: the picker can walk the server's own drives, so
	 * anybody who may manage the library has somewhere to go from here, whichever device they
	 * are sitting at, and there is no case where the button is a dead end. */

	let removing = $state<Root | null>(null);
	let removeOpen = $state(false);

	/* And again whenever a share or a restrict moves. */
	reloadOnLibraryChange(() => library.load());

	/* A scan records a folder as it finds a file in it: while one is open out over a root still
	   being scanned, the files arriving bring its folders in, at a walking pace. */
	whenChanged(
		arrivals,
		new WalkingPace(() =>
			library.roots.some((root) => root.scanning && opened.has(root.id))
				? library.load()
				: undefined
		)
	);

	/** What an open root with no folders inside says: still being scanned, or truly none. */
	const STILL_SCANNING =
		'Sift is still scanning this folder. The folders inside it appear here as Sift finds them.';
	const NOTHING_INSIDE = 'No folders inside this one.';

	/* Adding a folder (the button and its dialog) is `AddFolder`, shared with the empty Browse
	   wall of an install that has no folders yet. */

	/* Change location, from one library folder's row: that folder's own place, and that folder
	   alone. Several move together only when several are picked. */
	let relocating = $state(false);
	let relocateFrom = $state('');
	let relocatePicked = $state<string[]>([]);

	function askWhereItMoved(root: Root) {
		({ from: relocateFrom, picked: relocatePicked } = oneFolder(root));
		relocating = true;
	}

	onMount(async () => {
		// The roots first, then the picker, and only if this account may manage the library.
		await library.load();
		if (library.canManage) await picker.open();
	});

	/* What the local badge says, and it names the COMPUTER where the machine will say what it is
	 * called. */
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
		/* The folder's grant goes with it on the server, once nothing else uses it, so the
		   picker is read again to stop offering it. */
		if (library.canManage) await picker.open();
	}

	/* Picking several folders together. Sharing or hiding a run of folders is the commonest
	 * thing anybody wants to do to several things together here, so the tree selects like every
	 * other surface. */
	const selection = new Selection();

	/** Every folder on screen, in the order the tree draws them. What a run is resolved against. */
	function drawn(): string[] {
		const walk = (nodes: FolderNode[]): string[] =>
			nodes.flatMap((node) => [node.id, ...walk(node.children ?? [])]);
		return walk(library.tree);
	}

	/* The rows as the screen draws them, library folders and the folders opened out under them
	   alike: what a Shift run and Ctrl+A are resolved against, so they take what a hand sees. */
	let folderList = $state<HTMLElement | null>(null);
	function onScreen(): string[] {
		if (!folderList) return drawn();
		return [...folderList.querySelectorAll(`[${TILE_ID}]`)].flatMap(
			(row) => row.getAttribute(TILE_ID) ?? []
		);
	}

	/* Escape lets go, Ctrl+Z takes back the last row that was picked, and a hold picks (the touch
	   way), each the walls' own. */
	const gesture = new TileGesture(selection, onScreen);

	/** What a menu acts on: everything picked when its row is, that row alone otherwise. */
	function targets(id: string): string[] {
		return actsOn(selection, id, drawn());
	}

	/* What the presses over several folders need to know about each. */
	const pickedAt: PickedAt = {
		parentOf: (id) => library.folder(id)?.parent_id,
		nameOf: (id) => library.folder(id)?.name ?? 'A folder',
		placeOf: (id) => {
			const folder = library.folder(id);
			return folder && { rootId: folder.root_id, top: folder.parent_id === null };
		}
	};

	/** The library folder a picked top folder is, or nothing for a folder inside one. */
	function rootOfTop(id: string): Root | undefined {
		const folder = library.folder(id);
		if (!folder || folder.parent_id !== null) return undefined;
		return library.roots.find((root) => root.id === folder.root_id);
	}

	/** Read the library again after a press that changed a mark, whatever came of it. */
	function reread(pressed: Promise<Settled>) {
		void pressed.then(() => library.load());
	}

	/** The rows for several picked folders, for the bar and for a picked row's menu. */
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
		/* Change location over several library folders, offered where they all sit in one place:
		   the sheet opens on that place. A folder inside one is not offered it. */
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

	/* A library folder's row is picked as its top folder. */
	const pickedNow = (root: Root): boolean => {
		const top = topFolders.get(root.id);
		return top !== undefined && selection.has(top.id);
	};
	const severalAt = (root: Root): boolean => pickedNow(root) && selection.count > 1;

	/** A press on a library folder's row: the walls' picking rules first, opening it out otherwise. */
	function pressRoot(root: Root, event: MouseEvent | KeyboardEvent) {
		const top = topFolders.get(root.id);
		if (top && gesture.handled(top.id, event)) return;
		openOut(root.id);
	}

	/* The bar's rows, over what is picked, in the screen's order. */
	const barOn = $derived(selection.ordered(drawn()));
	const shape = $derived(barShape(pickedVerbs(barOn)));

	/* On the document, ahead of the window Settings listens on: see `pickKeys`. */
	const pickKeyed = pickKeys(gesture, () => folderList);
	function letGo(event: KeyboardEvent) {
		pickKeyed(event);
	}

	/* Anything that leaves the tree leaves the selection with it, or the bar goes on counting
	   rows nobody can see. */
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

	/* Hiding a whole selection: ONE call, so one sentence afterwards. */
	async function hideFolders(ids: string[], wanted: boolean) {
		/* One write a folder, said in one toast that names what stayed: `hideFoldersWith`. */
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

	/* The Share sheet the folder menu, a row's own sharing mark, or the bar opens. */
	let sheets = $state<FolderSheets | null>(null);

	/* Each folder's own import settings, under the list; its menu opens one folder's page. */
	let importing = $state<ImportingFolders | null>(null);

	function askToShare(id: string, name: string) {
		sheets?.share([{ id, name }]);
	}

	/* A tree folder's own rows, a part each: what may leave this device, then who sees it. */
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
		/* A folder is the obvious scope for asking the catalogs: asking about everything instead,
		   to learn about the folder you just filled, is minutes of asking about files settled
		   weeks ago on a large library. */
		const scan = scanVerb(
			'Scan this folder',
			() => void library.rescanFolder(rootOfFolder.get(id), id, name)
		);
		const enrich = enrichVerb('Auto-enrich this folder', () => void enrichFolder(id, name));
		const own = session.isAdmin ? [enrich, scan] : [scan];
		return menuGroups([...own, ...folderMenuParts(context, marks).flat()]);
	}

	/* The top folder of each root, by root. */
	/** What is inside one library folder, as the tree draws it: the children of its own top row. */
	function insideRoot(rootId: string): FolderNode[] {
		const top = topFolders.get(rootId);
		if (!top) return [];
		return library.tree.find((node) => node.id === top.id)?.children ?? [];
	}

	/* Which root each folder belongs to. */
	const rootOfFolder = $derived(
		new Map(library.folders.map((folder) => [folder.id, folder.root_id]))
	);

	/* Everything a library folder can be told, declared once. */
	/* What the mark on a folder on another machine says. */
	const NAS_SAYS = {
		here: 'On a network drive',
		asking: 'On a network drive. Sift is checking whether the drive answers.',
		silent:
			"The drive isn't answering. Sift keeps everything it knows about the folder and tries the drive again.",
		missing:
			"The drive is there, but this folder isn't on the drive any more. If you moved the folder, use Change location."
	} as const;

	function nasSays(root: Root): string {
		if (root.reachable == null) return NAS_SAYS.asking;
		if (root.reachable) return NAS_SAYS.here;
		return root.presence === 'missing' ? NAS_SAYS.missing : NAS_SAYS.silent;
	}

	function rootVerbs(root: Root): Verb[] {
		const verbs: Verb[] = [];
		/* About THIS folder, the way a file's own Run task is about the files picked, so it
		   stays here rather than going to Tasks, and it means what the Scan task's Run now
		   means: read the files and stop. */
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
		// Where downloads go is not here, and that is deliberate.
		verbs.push({
			id: 'moved',
			label: COPY.name,
			icon: 'drive_file_move',
			group: 'change',
			run: () => askWhereItMoved(root)
		});
		/* The two this row offers that a menu over the name alone would. */
		const folder = topFolders.get(root.id);
		if (session.isAdmin && folder) {
			verbs.push(
				enrichVerb('Auto-enrich this folder', () => void enrichFolder(folder.id, root.name))
			);
			/* Who sees it and what may leave this device, the rows every folder menu draws,
			   about the top folder as above. */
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

	/* Read, and none added: the pane asks for the first one and nothing else about folders. */
	const noFolders = $derived(!library.loading && library.roots.length === 0);

	const topFolders = $derived(
		new Map(
			library.folders
				.filter((folder) => folder.parent_id === null)
				.map((folder) => [folder.root_id, folder])
		)
	);

	/* Which folders are already in the vault, so the row offers the way out rather than the way
	 * in. */
	const hiddenFolders = $derived(
		new Set(library.folders.filter((folder) => folder.hidden).map((folder) => folder.id))
	);

	/* The preferences registered into the "Library" section, and writing one back. */
	const PREFERENCES_SECTION = 'Library';
	let preferences = $state<SettingEntry[]>([]);

	onMount(() => {
		void loadPreferences();
	});

	/* And again when a setting moves somewhere else: this account in a browser, a second window,
	 * or another admin changing one the installation shares. */
	whenChanged(settingChanges, () => void loadPreferences());

	async function loadPreferences() {
		try {
			const sections = await fetchSettings();
			// Named rather than chained, so the "this pane draws whatever the server declares"
			// claim is one a checker can see: the build looks for a section name beside a read of
			// that section's settings list, and a chain would hide the second half, leaving every
			// setting registered into Library reading as one nothing on any screen could reach.
			const section = sections.find((one) => one.name === PREFERENCES_SECTION);
			preferences = section?.settings ?? [];
		} catch {
			preferences = [];
		}
	}

	async function savePreference(key: string, value: unknown) {
		const previous = preferences;
		// Optimistic, and put back only if the server refuses: the same shape every other pane uses.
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
		// The tree is what changed: a hidden folder leaves it, and everything under it goes too.
		if (moved.length > 0) await library.load();
	}
</script>

<svelte:head><title>Library - Sift</title></svelte:head>

<PaneLede text={FOLDERS_LEDE} />

<!--
	The first folder can be added here as well as on Browse's empty wall, so the offer of where
	downloads go is mounted on both: it shows once, when the first folder lands.
-->
<DownloadFolderOffer {library} />

{#if library.failed}
	<Problem message={library.failed} />
{:else}
	{#if library.canManage || (library.loading && session.isAdmin)}
		<!-- While something is picked a press picks, so the rows' words are not selected under
		     it; with nothing picked they select by a drag as ever. -->
		<section
			aria-label="Your folders"
			bind:this={folderList}
			class:picking={selection.count > 0}
			{@attach (node) => on(node, 'mousedown', keepTextStill)}
		>
			{#if noFolders}
				<!-- The pane is this one question until there is a folder. -->
				<Empty scope="page" icon="folder" title="No folders yet">
					Add a folder and Sift imports the photos and videos in it.
					{#snippet action()}<AddFolder {library} {grants} {picker} offer />{/snippet}
				</Empty>
			{:else}
				<!-- ONE LIST, whole: every library folder is on screen, however many there are. -->
				<!-- A button, not a form. -->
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
							<!-- Picked with the folders inside it, as its top folder; a picked row's menu
					     acts on everything picked and says how many. -->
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
												<!--
											No dragging here, deliberately. Dragging a folder here to
											move the real files on the disk would be a gesture nobody
											could find, on a screen nobody would look for it on.
										-->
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

								<!--
							Right-click a library folder and get the same two verbs its subfolders
							have.
						-->
								<!-- What is inside, one press away, behind the row's arrow, which
						     `DataRow` draws at the end of the row, pointing down, where every
						     list that folds draws it. This is the folder tree, under the row it
						     is about, rather than a second list further down the page. -->
								<!-- A hold here picks the row, the touch way the walls have. -->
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
											<!--
										The same mark the tree draws one level down, on the same
										folder.
									-->
											<SharingMark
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
											<!--
										Two states, because the server proves two: the folder answers,
										or it does not.
									-->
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
												label="Sift can't see this folder. Check that its drive is connected."
											>
												<span
													class="badge down"
													role="img"
													aria-label="Sift can't see this folder. Check that its drive is connected."
												>
													<Icon name="warning" size={14} />
												</span>
											</Tooltip>
										{:else}
											<!--
										WHICH disk in this computer, where the machine will say, and
										that it is one of them where it will not.
									-->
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
				{/if}
			{/if}
		</section>
		{#if !noFolders}
			<!-- Where each folder's files go once Sift has finished with them. -->
			<MoveRules />
			<ImportingFolders bind:this={importing} />
		{/if}
	{/if}

	<!--
		The preferences registered into this section, drawn through the row like everywhere else.
	-->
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

<!-- Sift's OWN folders, under the ones it can see. -->
<StorageFolders />

{#snippet folderMenu(id: string, name: string)}
	<!--
		Asking about what is in it, then who sees it: sharing is about which account and hiding is
		about nobody, but both answer who sees this folder, the part every menu in Sift keeps
		together. On a picked row, the same rows over everything picked, headed with how many.
	-->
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

<!-- Escape lets go before Settings hears it, and Ctrl+Z takes back the last folder picked. -->
<svelte:document onkeydown={letGo} />

<!-- The bar every other wall has, over the folders that are picked: the rows a folder menu draws
     (`pickedFolderVerbs`), so the bar and a picked row's menu never disagree. -->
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
	consequence="Sift stops showing the folder's files, and your files stay on your disk. Add the folder back within thirty days to keep its tags, People and ratings."
	more="What you hid or restricted in it is hidden or restricted again when you add it back. What you shared with guests isn't shared again until you share it."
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

	.subject {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		min-inline-size: 0;
	}

	/* Indented under the row it belongs to, and quieter than it: this is what is inside that
	   folder rather than another list of libraries. */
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

	/* A folder's name and its path end in an ellipsis where the row runs out, never cut through
	   a letter: the subject clips, and `text-overflow` on it reaches only its own text, not
	   these lines inside it. */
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

	/* Clear of the panel above it. Without this the button's border would meet the panel's
	   border and the two read as one control. */
	.add-folder {
		margin-block-end: var(--space-4);
	}

	/* Only ever drawn on a folder that is somewhere else, so it is a mark rather than a label. */
	/* Round, so it reads as a lamp rather than as another button in a row that already has one. */
	/* 1.5rem, which is 1.75 less fifteen per cent, with a 14px glyph in it. */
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

	/* On a disk in this device. Quieter than the network's green, because it is the ordinary
	   case: it is here to be READ, not to be noticed. */
	.badge.local {
		background: var(--sift-surface-4);
		color: var(--sift-ink-2);
	}

	.badge.down {
		background: var(--sift-bad-bg);
		color: var(--sift-bad-text);
	}
</style>
