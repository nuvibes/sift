<script lang="ts">
	import { Button, Empty, Pressable, TextInput, Hint } from '$lib/components/common';
	import { Loading, RowSkeleton } from '$lib/components/common';
	import Scroller from '$lib/components/common/Scroller.svelte';
	/* The file explorer: Browse, taken out of tiles and into folders. */
	import { onMount, untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { SvelteMap, SvelteSet } from 'svelte/reactivity';
	import { whenNear } from '$lib/grid/near';
	import { picture } from '$lib/grid/pictures.svelte';
	import { api } from '$lib/api/client';
	import * as facts from '$lib/library/facts';
	import Icon from '$lib/components/Icon.svelte';
	import { thumbUrl } from '$lib/entity/art';
	import { copiesSaid } from '$lib/entity/entity-counts';
	import ContextMenu from '$lib/components/common/ContextMenu.svelte';
	import BatchRename from '$lib/organize/BatchRename.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import SharingMark from '$lib/components/common/SharingMark.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import FolderGround from '$lib/library/FolderGround.svelte';
	import FolderSheets from '$lib/library/FolderSheets.svelte';
	import FolderNewLocation from '$lib/library/FolderNewLocation.svelte';
	import FolderProperties, { countOf } from '$lib/library/FolderProperties.svelte';
	import {
		askForFolders,
		folderMarks,
		folderMenuParts,
		refusedOf
	} from '$lib/library/folder-verbs';
	import { browseFolderVerbs } from '$lib/library/browse-folder-verbs';
	import {
		createSetVerb,
		createSetsFrom,
		zipKey,
		zipsIn,
		type Zip
	} from '$lib/library/folder-photo-sets';
	import { BrowseFolderPicks } from '$lib/library/browse-folder-picks.svelte';
	import { swapMode } from '$lib/swap/mode.svelte';
	import { menuGroups, type Verb } from '$lib/components/common/verbs';
	import { enrichFolder } from '$lib/entity/enrich-many.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { setFolderVault, setHidden } from '$lib/library/hiding';
	import { gridSize } from '$lib/grid/grid.svelte';
	import { FOLDERS_DEFAULT_SORT } from '$lib/grid/sort-state.svelte';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { Library } from '$lib/library/library.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Modal from '$lib/components/common/Modal.svelte';
	import PickDialog from '$lib/components/common/PickDialog.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { FileVerbs, Selection, VerbMenuItems } from '$lib/components/common';
	import { filesUnder, namingFolder, overFolder } from '$lib/library/folder-add-to';
	import type { Folder } from '$lib/library/tree';
	import type { components } from '$lib/api/schema';
	import { GREYED } from '$lib/tips/greyed';

	/** The three ways of looking at a folder's folders: `list`, one name per line; `columns`,
	 * flowed down then across, using a wide window; `thumbs`, a picture each, when the name is
	 * not known. */
	export type FolderView = 'list' | 'columns' | 'thumbs';

	interface Props {
		/** Which folder is open, or null for the top. Owned by the ADDRESS, so it comes in one way. */
		here?: string | null;
		/** Somebody walked into a folder, or back up. The screen puts it in the address. */
		onmove?: (folderId: string | null) => void;
		/** The way back up, as far as the rows can say it, so the screen can draw it above its title. */
		ontrail?: (steps: { id: string; name: string }[]) => void;
		/** A list of names, or a wall of pictures: owned by the SCREEN, whose toolbar holds every
		 * "how should this look" control, so this mode looks like the wall it belongs to. */
		view?: FolderView;
		/** Whether this is the WHOLE screen rather than a band above a wall: at the top of the
		 * tree there are no loose files, so the list takes no scrolling box of its own (the
		 * frame scrolls) and no half-window cap. */
		whole?: boolean;
		/** How many folders are on screen, for a screen that draws the number elsewhere: at the
		 * top, with no wall, it comes from the very list drawn (as `AssetGrid.oncount`). */
		oncount?: (total: number) => void;
		/** WHICH folders are directly inside this one, for the screen's EMPTY STATE, which tells
		 * "nothing loose here" from "nothing at all". */
		onlisted?: (folderIds: string[]) => void;
		/** Which order the folders are in (`folderOrders`), owned by the SCREEN like the view:
		 * the control is the bar's order menu. */
		sort?: string;
	}

	let {
		here = null,
		onmove,
		ontrail,
		view = 'list',
		whole = false,
		oncount,
		onlisted,
		sort = FOLDERS_DEFAULT_SORT
	}: Props = $props();

	function goTo(folderId: string | null) {
		onmove?.(folderId);
	}

	/* Which shape a folder is drawn as: a row in both list views, a tile in the picture one. */
	const shape = $derived(view === 'thumbs' ? 'tile' : 'row');

	/* How tall a folder's picture is: the wall's own row height, so ONE slider moves both; null
	   leaves the stylesheet's default to answer. */
	const artHeight = $derived(gridSize.step === null ? null : `${gridSize.step}px`);

	let folders = $state<Folder[]>([]);
	let loaded = $state(false);
	let failed = $state(false);
	let failure: unknown = $state(null);
	/* One cover per folder, for the picture view, fetched as a folder is drawn. */
	const covers = new SvelteMap<string, string | null>();
	const asked = new Set<string>();
	/* The folders whose tile has come near the screen; only those mount their still. */
	const nearTiles = new SvelteSet<string>();

	onMount(() => void load());

	/* And again the moment a share, a restrict or a rearrangement moves, which changes the marks or
	 * the list itself, as on the Library screen and the entity walls. */
	reloadOnLibraryChange(() => {
		void load();
		void loadZips(here);
	});

	/* THE ZIP FILES OF PICTURES IN THE OPEN FOLDER, drawn after its folders: what a Photo Set can be
	 * created from beside them. An admin's only, as that press is; none at the top of the tree. */
	let zips = $state<Zip[]>([]);
	let zipsReading = 0;
	const zipByKey = $derived(new Map(zips.map((zip) => [zipKey(zip), zip])));

	$effect(() => void loadZips(here));

	async function loadZips(folderId: string | null): Promise<void> {
		const ticket = ++zipsReading;
		if (folderId === null || !session.isAdmin) {
			zips = [];
			return;
		}
		try {
			const found = await zipsIn(folderId);
			if (ticket === zipsReading) zips = found;
		} catch {
			// A folder gone since: its ZIP files go with it.
			if (ticket === zipsReading) zips = [];
		}
	}

	/* Only the newest read may land: a bell rings about once a second while files are imported. */
	let reading = 0;

	/* A re-read keeps the list on screen and lands only what changed: blanking it to the skeleton on
	 * every bell is a flash, and re-rows the wall under the band. */
	async function load() {
		const ticket = ++reading;
		/* A count under a folder is exactly what these changes move, so the tallies are asked again,
		 * the last figure shown until the new one lands. */
		talliesAsked.clear();
		try {
			const answer = await api.get<components['schemas']['FoldersView']>('/library/folders');
			if (ticket !== reading) return;
			if (!loaded || failed || JSON.stringify(answer.folders) !== JSON.stringify(folders))
				folders = answer.folders;
			failed = false;
		} catch (error) {
			if (ticket !== reading) return;
			/* A re-read that fails leaves the list it has; only a first read says it could not. */
			if (!loaded) {
				[failed, failure] = [true, error];
				folders = [];
			}
		} finally {
			if (ticket === reading) loaded = true;
		}
	}

	const byId = $derived(new Map(folders.map((folder) => [folder.id, folder])));
	const current = $derived(here === null ? null : (byId.get(here) ?? null));

	/* What is directly inside where we are, sorted HERE so the order does not depend on how the
	 * rows arrived and cannot change under the pointer when a cover lands. */
	const children = $derived(
		folders
			.filter((folder) => {
				const parent = folder.parent_id ?? null;
				if (parent === here) return true;
				/* At the top, a folder whose PARENT is not in the answer belongs here too: a folder
				 * shared inside a restricted one is visible without its parent (nearest wins), and
				 * dropping it would make the share reachable from nowhere. */
				return here === null && parent !== null && !byId.has(parent);
			})
			.slice()
			.sort(inOrder)
	);

	/* The order, applied HERE: the whole tree arrives in one answer, so nothing is paged. */
	function inOrder(one: Folder, other: Folder): number {
		const byName = one.name.localeCompare(other.name, undefined, { sensitivity: 'base' });
		if (sort === 'name_za') return -byName;
		if (sort === 'name_az') return byName;

		/* The four orders that need the second request: name order breaks ties and holds the
		 * list steady until the facts land. */
		const mine = ordering.get(one.id);
		const theirs = ordering.get(other.id);
		if (sort === 'largest' || sort === 'smallest') {
			const by = (mine?.file_count ?? 0) - (theirs?.file_count ?? 0);
			if (by !== 0) return sort === 'largest' ? -by : by;
			return byName;
		}
		const at = mine?.newest_at ?? null;
		const other_at = theirs?.newest_at ?? null;
		if (at === null && other_at === null) return byName;
		if (at === null) return 1;
		if (other_at === null) return -1;
		if (at !== other_at) return sort === 'newest' ? other_at - at : at - other_at;
		return byName;
	}

	/* WHAT AN ORDER NEEDS, ASKED FOR ONLY WHEN AN ORDER NEEDS IT: the tree carries no counts
	 * (`_VISIBLE_FOLDERS`), so size and time orders come from their own request, keyed by the
	 * folder looked at. */
	let ordering = $state(new SvelteMap<string, components['schemas']['FolderFacts']>());

	$effect(() => {
		const needed = sort !== 'name_az' && sort !== 'name_za';
		const parent = here;
		if (!needed) return;
		void loadFacts(parent, sort === 'newest' || sort === 'oldest');
	});

	/* The newest file under each folder walks its files, so only an order by time asks for it. The
	 * facts are an admin's: a guest's folders stay by name. */
	async function loadFacts(parent: string | null, newest: boolean): Promise<void> {
		if (!session.isAdmin) return;
		try {
			const said = await api.get<components['schemas']['FoldersFacts']>('/library/folders/facts', {
				query: { ...(parent === null ? {} : { parent }), ...(newest ? { newest } : {}) }
			});
			// Still the folder being looked at: two quick steps down are enough to change it.
			if (here !== parent) return;
			const next = new SvelteMap<string, components['schemas']['FolderFacts']>();
			for (const one of said.folders) next.set(one.id, one);
			ordering = next;
		} catch {
			// A library that could not be read. Left empty, which sorts by name.
		}
	}

	/** The way back up, top-most first. Read from the rows rather than from the path text. */
	const trail = $derived.by(() => {
		const path: Folder[] = [];
		let walk = current;
		while (walk) {
			path.unshift(walk);
			walk = walk.parent_id ? (byId.get(walk.parent_id) ?? null) : null;
		}
		return path;
	});

	/* Handed up to the screen, which has none of the names, rather than it fetching the tree again. */
	$effect(() => {
		ontrail?.(trail.map((step) => ({ id: step.id, name: step.name })));
	});

	/* Told only once the answer has landed, or the header would flash zero on the way to ten. */
	$effect(() => {
		if (loaded) oncount?.(children.length);
	});

	/* And which they are, for the wall's empty state, on the same condition. */
	$effect(() => {
		if (loaded) onlisted?.(children.map((folder) => folder.id));
	});

	/** What names this folder to the rest of the application: its id. */
	function nameFor(folder: Folder): string {
		return folder.id;
	}

	/** A new folder, from OUTSIDE: the toolbar's button, since a full band has no background. */
	export function newFolder(): void {
		askToMake();
	}

	/** What the folder looked at IS, from OUTSIDE: the ground is the wall's, the folder is ours. */
	export function showProperties(): void {
		if (current) void properties?.askAboutProperties(current);
	}

	/* SEVERAL FOLDERS PICKED, as every wall picks; a picked row's menu acts on all of them. */
	const picks = new BrowseFolderPicks({
		folder: (id) => byId.get(id),
		zip: (id) => zipByKey.get(id),
		drawn: () => [...children.map((folder) => folder.id), ...zips.map(zipKey)],
		share: (picked) => sheets?.share(picked),
		reload: async () => {
			await Promise.all([load(), loadZips(here)]);
		}
	});

	/* Walking into another folder lets go of the picks this one had. */
	$effect(() => {
		const here = [...children.map((folder) => folder.id), ...zips.map(zipKey)];
		untrack(() => picks.selection.retain(here));
	});

	/** A folder's menu, in the parts every menu has: its own rows, Add to, what may leave this
	 *  device and who sees it, the delete last and alone; or the rows for every folder picked. */
	function folderMenuOf(folder: Folder, on: string[], addTo: Verb | undefined): Verb[][] {
		if (on.length > 1) return menuGroups(picks.verbs(on));
		const own = browseFolderVerbs({
			isAdmin: session.isAdmin,
			inside: folder.parent_id !== null,
			inSwap: swapMode.has('folder', folder.id),
			handlers: {
				move: () => askToMove(folder),
				relocate: () => {
					relocating = folder;
					relocatingOpen = true;
				},
				rename: () => askToRename(folder),
				renameFiles: () => {
					renamingFiles = folder.id;
					renameFilesOpen = true;
				},
				enrich: () => void enrichFolder(folder.id, folder.name),
				scan: () => void library.rescanFolder(folder.root_id, folder.id, folder.name),
				properties: () => void properties?.askAboutProperties(folder),
				remove: () => void askToDelete(folder),
				swap: () => picks.swap([folder.id]),
				createSet: () => void createSetsFrom([folder.id], () => undefined)
			}
		});
		const handlers = {
			hide: (hidden: boolean) => void hideFolder(folder, hidden),
			share: () => sheets?.share([folder]),
			ask: () => askForFolders([folder])
		};
		const marks = folderMarks(folder, () => void load());
		const parts = folderMenuParts(
			{ isAdmin: session.isAdmin, hidden: folder.hidden, handlers },
			marks
		);
		return menuGroups([...own, ...(addTo ? [addTo] : []), ...parts.flat()]);
	}

	/** The two marks on the folder being looked at, for the ground's menu, as `showProperties`. */
	export const groundMarks = () =>
		current && session.isAdmin ? folderMarks(current, () => void load()) : undefined;

	/** The one request behind the panel, an admin's hover tally and the delete's warning, filling the
	 *  tally cache on the way, so they never disagree. An admin's alone: the panel says what it can
	 *  without it. `copies` reads every copy on disk. */
	async function propertiesOf(
		folder: Folder,
		copies = false
	): Promise<components['schemas']['FolderProperties']> {
		if (!session.isAdmin) throw new Error('admins only');
		const said = await api.get<components['schemas']['FolderProperties']>(
			`/library/folders/${encodeURIComponent(folder.id)}/properties`,
			copies ? { query: { copies } } : undefined
		);
		tallies.set(folder.id, said);
		talliesAsked.add(folder.id);
		return said;
	}

	/* WHAT IS UNDER A FOLDER, ON THE WAY PAST, asked once per folder when a pointer first crosses it,
	 * never up front: an admin's from the properties, a guest's the count of the files they may see. */
	type Tally = Pick<components['schemas']['FolderProperties'], 'file_count'> &
		Partial<Pick<components['schemas']['FolderProperties'], 'size_bytes' | 'folder_count'>>;
	const tallies = new SvelteMap<string, Tally | null>();
	const talliesAsked = new Set<string>();

	async function tallyFor(folder: Folder): Promise<void> {
		if (talliesAsked.has(folder.id)) return;
		talliesAsked.add(folder.id);
		try {
			if (session.isAdmin) await propertiesOf(folder);
			else {
				const { file_count } = await api.get<components['schemas']['FolderDetail']>(
					`/library/folders/${encodeURIComponent(folder.id)}`
				);
				tallies.set(folder.id, { file_count });
			}
		} catch {
			// A folder whose disk has gone: said, rather than "Reading..." for ever.
			tallies.set(folder.id, null);
		}
	}

	/* Sharing, the report and hiding a folder from here, through the same sheets and helpers as the
	 * tree in Settings: a share reaches everything inside, including what arrives later. */
	let sheets = $state<FolderSheets | null>(null);
	let properties = $state<FolderProperties | null>(null);
	let renameFilesOpen = $state(false);
	let renamingFiles = $state<string | null>(null);

	async function hideFolder(folder: Folder, hide: boolean) {
		const moved = await setHidden([folder.id], hide, {
			noun: 'folder',
			named: (id) => thing('folder', id, folder.name),
			set: setFolderVault
		});
		if (moved.length > 0) await load();
	}

	/** One picture to stand for a folder, in the picture view. Asked once per folder, ever, and
	 * for its first file alone: the files under it are not counted for a cover. */
	async function coverFor(folder: Folder): Promise<void> {
		if (asked.has(folder.id)) return;
		asked.add(folder.id);
		try {
			const page = await api.get<components['schemas']['AssetPageResponse']>('/assets', {
				query: { in: nameFor(folder), limit: '1', counted: 'false' }
			});
			const first = page.items.find((item) => item.thumb && !item.concealed);
			// Through the one address a tile's still uses, so a still cut again is fetched again.
			covers.set(folder.id, first ? thumbUrl(first) : null);
		} catch {
			covers.set(folder.id, null);
		}
	}

	// Only a tile near the screen asks for its cover, so a folder of many folders asks for the
	// covers somebody can see.
	$effect(() => {
		if (view !== 'thumbs') return;
		for (const folder of children) if (nearTiles.has(folder.id)) void coverFor(folder);
	});

	/* Making a folder, renaming one and moving one: the server decides whether Sift may change
	 * files here, and its refusal is a sentence drawn in the dialog where the name was typed. */
	const library = new Library();
	let asking = $state<'make' | 'rename' | null>(null);
	let subject = $state<Folder | null>(null);
	let typed = $state('');
	let refusal = $state<string | null>(null);
	let movingOpen = $state(false);
	/* Move folder: the folder becomes a library folder of its own elsewhere. */
	let relocating = $state<Folder | null>(null);
	let relocatingOpen = $state(false);

	/* Add to's host gets an empty selection: a folder's menu acts on its files, not the wall's picks. */
	const nothingPicked = new Selection();

	function askToMake() {
		subject = current;
		typed = '';
		refusal = null;
		asking = 'make';
	}

	function askToRename(folder: Folder) {
		subject = folder;
		typed = folder.name;
		refusal = null;
		asking = 'rename';
	}

	async function settle() {
		const folder = subject;
		if (asking === 'make') {
			// At the top there is no folder open; a library folder is added in Settings.
			if (folder === null) {
				refusal =
					'Open the folder you want the new folder in first, then press Create folder again.';
				return;
			}
			refusal = await library.createFolder(folder.id, typed);
		} else if (asking === 'rename' && folder !== null) {
			refusal = await library.renameFolder(folder.id, typed);
		}
		if (refusal === null) {
			asking = null;
			await load();
		}
	}

	function askToMove(folder: Folder) {
		subject = folder;
		refusal = null;
		movingOpen = true;
	}

	/** Everywhere this folder could go: its own library, minus itself and anything inside it. */
	const destinations = $derived(
		subject === null
			? []
			: folders
					.filter(
						(one) =>
							one.root_id === subject?.root_id &&
							one.id !== subject?.id &&
							!(one.rel_path ?? '').startsWith(`${subject?.rel_path ?? ''}/`)
					)
					.map((one) => ({ id: one.id, name: one.rel_path || one.name }))
	);

	/* DELETING A FOLDER: the one thing on this screen that removes bytes, asked with the count
	 * in the question ("and the 1,954 files in it?") */
	let deleting = $state<Folder | null>(null);
	/* Bound to the dialog; `deleting` stays while the sheet fades, so the name does not vanish. */
	let deleteOpen = $state(false);

	/** What the delete removes. The copies on disk are read one by one, so only this asks for them. */
	let deletingCount = $state<components['schemas']['FolderProperties'] | null>(null);

	async function askToDelete(folder: Folder) {
		deleting = folder;
		deletingCount = null;
		deleteOpen = true;
		try {
			const said = await propertiesOf(folder, true);
			// Still the folder being asked about, or a slow answer would land under another name.
			if (deleting?.id === folder.id) deletingCount = said;
		} catch {
			// The warning without its figures is still true.
		}
	}

	async function deleteIt(folder: Folder) {
		const { said, refusal } = await library.deleteFolder(folder.id);
		if (refusal !== null) {
			toasts.show(refusal, { tone: 'error' });
			return;
		}
		if (said === null) return;
		if (said.job_id) {
			// Nothing has gone yet: the tree and the walls follow as the task goes.
			toasts.show(
				`Deleting ${folder.name} and the ${copiesSaid(said.files, said.copies)} in it. Activity shows the task.`,
				{ tone: 'info' }
			);
			return;
		}
		if (said.left_behind) {
			// A partial run said out loud: the directory stays for what Sift does not index.
			toasts.show(
				`Deleted ${said.files === 1 && said.copies <= 1 ? 'one file' : copiesSaid(said.files, said.copies)} from ${folder.name}. The folder is still on your disk because it holds something Sift doesn't index.`,
				{ tone: 'info' }
			);
		} else {
			toasts.show(
				said.files === 1 && said.copies <= 1
					? `Deleted ${folder.name} and the one file in it`
					: `Deleted ${folder.name} and the ${copiesSaid(said.files, said.copies)} in it`,
				{ tone: 'success' }
			);
		}
		await load();
	}

	async function moveTo(parentId: string) {
		const folder = subject;
		if (folder === null) return;
		movingOpen = false;
		const said = await library.moveFolder(folder.id, parentId);
		if (said) toasts.show(said, { tone: 'error' });
		else await load();
	}
</script>

<!--
	THE FOLDERS IN THIS ONE, as a band directly above the wall of files, which is the real `AssetGrid`
	(clickable, previewing, sized by the slider).
-->
<ContextMenu
	triggerClass="band-wrap {whole ? 'as-screen' : 'as-band'}"
	label={current ? current.name : 'Your folders'}
>
	<div class="band" class:whole>
		{#if failed}
			<Problem {failure} message="Sift couldn't read your folders." />
		{:else if !loaded}
			<Loading scope="part"><RowSkeleton rows={6} lines={1} lead="mark" /></Loading>
		{:else if children.length === 0 && here === null}
			<!-- Only at the TOP is an empty answer worth a sentence: no folders at all. -->
			<Empty scope="block">
				{session.isAdmin
					? 'No folders yet. Add a folder in Settings > Folders and its files appear here.'
					: 'No folders have been shared with you yet.'}
			</Empty>
		{:else if children.length > 0 || zips.length > 0}
			<!-- As a BAND it caps itself and scrolls inside; as the WHOLE screen the frame scrolls, and a
			     second scrollbar is forbidden. -->
			{#if whole}
				{@render folderList()}
			{:else}
				<Scroller>
					{@render folderList()}
				</Scroller>
			{/if}
		{/if}
	</div>
	<!-- The menu on the BACKGROUND of the band, a file manager's gesture; the toolbar's button calls
	     the same function. -->
	{#snippet items()}
		<FolderGround
			onnew={askToMake}
			onproperties={current ? showProperties : undefined}
			marks={groundMarks()}
		/>
	{/snippet}
</ContextMenu>

{#snippet folderList()}
	<ul class={view} style:--folder-art={artHeight}>
		{#each children as folder (folder.id)}
			<li>
				<!-- Declared under the `<li>`: as a direct child of a component a snippet becomes its
				     prop, and `howMuch` is not one of `ContextMenu`'s. -->
				{#snippet howMuch()}
					{@const under = tallies.get(folder.id)}
					{#if under === undefined}
						<span class="tally">Reading&hellip;</span>
					{:else if under === null}
						<span class="tally">Not known</span>
					{:else}
						<span class="tally">
							<Icon name="article" size={14} />
							{under.file_count.toLocaleString()}
						</span>
						<!-- And the room they take, as Properties writes it, in the file-size filter's glyph. -->
						{#if under.size_bytes !== undefined}
							<span class="tally">
								<Icon name="hard_disk" size={14} />
								{facts.size(under.size_bytes) ?? facts.size(0)}
							</span>
						{/if}
						{#if under.folder_count !== undefined}
							<span class="tally">
								<Icon name="folder" size={14} />
								{under.folder_count.toLocaleString()}
							</span>
						{/if}
					{/if}
				{/snippet}
				<ContextMenu triggerClass="menu-wrap" label={folder.name}>
					<!-- HOW MUCH IS IN IT, on the way past: figures and their glyphs, a label. -->
					<Tooltip
						label=""
						detail={howMuch}
						stretch={view === 'thumbs'}
						shrinks
						placement={view === 'thumbs' ? 'top' : 'right'}
					>
						{@render folderRow(folder)}
					</Tooltip>

					{#snippet items()}{@render folderMenu(folder)}{/snippet}
				</ContextMenu>
			</li>
		{/each}
		{#each zips as zip (zipKey(zip))}
			<li>
				<ContextMenu triggerClass="menu-wrap" label={zip.name}>
					{@render zipRow(zip)}
					{#snippet items()}{@render zipMenu(zip)}{/snippet}
				</ContextMenu>
			</li>
		{/each}
	</ul>
{/snippet}

<!-- A ZIP file among the folders: picked as they are, and opening the Photo Set it already is. -->
{#snippet zipRow(zip: Zip)}
	{@const key = zipKey(zip)}
	<Pressable
		class={shape}
		feedback="wash"
		radius="md"
		picked={picks.selection.has(key)}
		data-tile-id={key}
		onclick={(event) => {
			if (picks.gesture.handled(key, event) || zip.photo_set_id === null) return;
			void goto(`/photo-sets/${encodeURIComponent(zip.photo_set_id)}`);
		}}
		onpointerdown={(event) => picks.gesture.pressStart(key, event)}
		onpointerup={() => picks.gesture.pressEnd()}
		onpointerleave={() => picks.gesture.pressEnd()}
		onpointercancel={() => picks.gesture.pressEnd()}
	>
		{#if view === 'thumbs'}
			<span class="art"><Icon name="folder_zip" size={20} /></span>
		{:else}
			<Icon name="folder_zip" size={18} />
		{/if}
		<span class="foot"><span class="what">{zip.name}</span></span>
	</Pressable>
{/snippet}

<!-- A ZIP file offers one thing, or the one thing it shares with every folder picked beside it. -->
{#snippet zipMenu(zip: Zip)}
	{@const on = picks.targets(zipKey(zip))}
	{@const verbs =
		on.length > 1
			? picks.verbs(on)
			: [createSetVerb(() => void createSetsFrom([], () => void loadZips(here), [zip]))]}
	{#each menuGroups(verbs) as part (part[0].id)}
		<ContextMenuGroup>
			<VerbMenuItems verbs={part} ids={on} />
		</ContextMenuGroup>
	{/each}
{/snippet}

<!-- The row itself, inside the label. -->
{#snippet folderRow(folder: Folder)}
	<Pressable
		class={shape}
		feedback="wash"
		radius="md"
		picked={swapMode.on ? swapMode.has('folder', folder.id) : picks.selection.has(folder.id)}
		data-tile-id={folder.id}
		onclick={(event) => {
			/* In swap mode a press picks the folder for the swap, as a card there does. */
			if (swapMode.on && session.isAdmin) picks.swap([folder.id]);
			else if (!picks.gesture.handled(folder.id, event)) goTo(folder.id);
		}}
		onpointerdown={(event) => picks.gesture.pressStart(folder.id, event)}
		onpointerup={() => picks.gesture.pressEnd()}
		onpointerleave={() => picks.gesture.pressEnd()}
		onpointercancel={() => picks.gesture.pressEnd()}
		onpointermove={() => void tallyFor(folder)}
	>
		{#if view === 'thumbs'}
			<!-- The still is mounted once its tile nears the screen, so a long list asks for the
			     pictures somebody can see. -->
			<span class="art" {@attach whenNear(() => nearTiles.add(folder.id))}>
				{#if nearTiles.has(folder.id) && covers.get(folder.id)}
					<!-- A still that will not load falls back to the folder's glyph. -->
					<img
						{@attach picture(() => covers.get(folder.id))}
						alt=""
						decoding="async"
						onerror={() => covers.set(folder.id, null)}
					/>
				{:else}
					<Icon name="folder" size={20} />
				{/if}
			</span>
		{:else}
			<Icon name="folder" size={18} />
		{/if}
		<!-- The name and its marks on ONE line, so every tile's hover wash is the same box. -->
		<span class="foot">
			<span class="what">{folder.name}</span>
			<SharingMark
				shared={folder.shared}
				restricted={folder.restricted}
				shared_here={folder.shared_here}
				restricted_here={folder.restricted_here}
				guests_off={folder.guests_off}
				hidden={folder.hidden}
				refused={refusedOf(folder)}
			/>
		</span>
	</Pressable>
{/snippet}

<!--
	What can be done to a folder from here, in the parts every menu has, the delete last and alone.
-->
{#snippet folderMenu(folder: Folder)}
	{@const on = picks.targets(folder.id)}
	<!-- Add to is the door every file menu opens, from the one declaration (`overFolder`). -->
	<FileVerbs items={[]} around={{ selection: nothingPicked }}>
		{#snippet children(verbs)}
			{@const door =
				session.isAdmin && on.length === 1
					? verbs.menu([]).find((one) => one.id === 'add')
					: undefined}
			{@const addTo = door
				? overFolder(door, folder, () => filesUnder(folder.id), namingFolder(folder.id))
				: undefined}
			{#each folderMenuOf(folder, on, addTo) as part (part[0].id)}
				<ContextMenuGroup>
					<VerbMenuItems verbs={part} ids={on} />
				</ContextMenuGroup>
			{/each}
		{/snippet}
	</FileVerbs>
{/snippet}

<FolderProperties bind:this={properties} {propertiesOf} />

<FolderSheets bind:this={sheets} />
<FolderNewLocation bind:open={relocatingOpen} folder={relocating} onstarted={() => void load()} />
<BatchRename bind:open={renameFilesOpen} folderId={renamingFiles} />

<!-- One dialog for both: what should this folder be called; the heading says which. -->
<Modal
	open={asking !== null}
	onOpenChange={(open) => {
		if (!open) asking = null;
	}}
	title={asking === 'rename' ? 'Rename this folder' : 'Create folder'}
	scrolls={false}
	description={asking === 'rename'
		? 'Give the folder a new name on your disk. The files inside keep their tags, People and ratings.'
		: 'Create a folder to sort files into. Sift adds the new folder inside the one you have open, on your disk and in your library.'}
>
	<form
		onsubmit={(event) => {
			event.preventDefault();
			void settle();
		}}
	>
		<Field label="Name" error={refusal ?? undefined}>
			{#snippet control({ id, describedBy, invalid })}
				<!-- svelte-ignore a11y_autofocus -->
				<TextInput {id} bind:value={typed} {describedBy} {invalid} autofocus />
			{/snippet}
		</Field>
		<div class="buttons">
			<Button onclick={() => (asking = null)}>Cancel</Button>
			<Hint
				onlyWhy
				heading={asking === 'rename' ? 'Rename' : 'Create'}
				sentence={typed.trim() ? '' : GREYED.noName}
			>
				<Button
					type="submit"
					tone="primary"
					icon={asking === 'rename' ? 'edit_square' : 'create_new_folder'}
					disabled={library.busy || typed.trim().length === 0}
				>
					{asking === 'rename' ? 'Rename' : 'Create'}
				</Button>
			</Hint>
		</div>
	</form>
</Modal>

<!-- The question names the folder AND how much is in it (`ConfirmDialog.consequence`), never "Are you
     sure?", which people learn to click through. -->
<ConfirmDialog
	bind:open={deleteOpen}
	title="Delete {deleting?.name ?? 'this folder'}?"
	consequence={deletingCount?.copies_on_disk == null
		? "This deletes the folder and every file Sift has indexed inside it from your disk. Nothing goes to the Recycle Bin, so you can't get the files back."
		: `This deletes ${copiesSaid(Math.min(deletingCount.file_count ?? deletingCount.copies_on_disk, deletingCount.copies_on_disk), deletingCount.copies_on_disk)}${deletingCount.folder_count ? ` and ${countOf(deletingCount.folder_count, 'folder')}` : ''} from your disk. Nothing goes to the Recycle Bin, so you can't get the files back.`}
	confirmLabel="Delete"
	onconfirm={() => {
		const folder = deleting;
		if (folder) void deleteIt(folder);
	}}
/>

<PickDialog
	bind:open={movingOpen}
	title="Move {subject?.name ?? 'this folder'}"
	subject="Move the folder anywhere in the same library folder. Everything inside the folder moves too, and Sift keeps what it knows about each file."
	choices={destinations}
	confirmLabel={() => 'Move folder'}
	onpick={(picked) => void moveTo(picked[0].id)}
/>

<style>
	/* The wrapper the context menu puts around a row is EXACTLY AS WIDE AS THE ROW, or the strip
	 * beside a name would answer for that folder and the ground's New folder could not be
	 * reached. */
	.band :global(.menu-wrap) {
		min-inline-size: 0;
	}

	.thumbs :global(.menu-wrap) {
		flex: 1;
	}

	/* The band's own wrapper, which the background menu hangs on, filling the band; as the WHOLE
	   screen it claims the rest of a filled body (`PageFrame.fillBody`). */
	:global(.band-wrap) {
		display: block;
		flex: 1;
	}

	/* AS A BAND, the ground swallows the frame's own gap under the header (`AssetGrid.beneath`),
	 * or the last 16px above the first tile belonged to nobody: a negative margin hands it back,
	 * padding takes it in, nothing moves. */
	:global(.band-wrap.as-band) {
		margin-block-end: calc(var(--page-gap) * -1);
		padding-block-end: var(--page-gap);
	}

	.band {
		display: grid;
		grid-template-rows: minmax(0, auto);
		/* PADDING, not a margin, so the gap below the folders is inside the menu's trigger. */
		padding-block-end: var(--space-3);
		/* Pulled back by a row's own padding, so a folder's glyph lines up with the title's and
		   the wall's first tile. */
		margin-inline-start: calc(var(--space-2) * -1);
	}

	/* As the whole screen there is nothing below to leave room for, and the frame already scrolls. */
	.band.whole {
		padding-block-end: 0;
	}

	/* A ceiling on the box that SCROLLS, not the list, which has no height to be bounded by. */
	.band:not(.whole) :global(.scroll-root) {
		/* A THIRD of the window: the wall below is what is IN the folder, read after the list. */
		max-block-size: 33vh;
	}

	/* No offset here: it is on `.band`, outside the box that scrolls. */
	.list,
	.columns,
	.thumbs {
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.list li,
	.columns li,
	.thumbs li {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	/* THE SAME NAMES, FLOWED DOWN AND THEN ACROSS: what a file manager calls List, filling a
	 * wide window in reading order (an `auto-fill` grid would read across and zig-zag the
	 * alphabet). */
	.columns {
		columns: 240px;
		column-gap: var(--space-6);
	}

	.columns li {
		break-inside: avoid;
	}

	/* The picture size follows the wall's own row height (one slider), in `minmax` columns that
	   fill the row as the wall's tiles do. */
	.thumbs {
		/* The default, here: `style:--folder-art` is dropped when nothing is chosen, and the
		   token gate needs the property defined somewhere other than inline. */
		--folder-art: 180px;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(var(--folder-art), 1fr));
		gap: var(--space-3);
	}

	.thumbs li {
		flex-direction: column;
		align-items: stretch;
	}

	/* A folder as a row, and as a tile: both `Pressable` surfaces. `:global`, a handed class. */
	.band :global(.row),
	.band :global(.tile) {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
		padding: var(--space-2);
		color: var(--sift-ink);
		font: var(--text-body);
		text-align: start;
	}

	/* A ROW IS AS WIDE AS ITS NAME, as the rail's rows are, so its hover wash and its sharing
	 * mark stay with the name; a long name ellipsises. */
	.band :global(.row) {
		inline-size: fit-content;
		max-inline-size: 100%;
	}

	.band :global(.tile) {
		flex: 1;
		inline-size: 100%;
		flex-direction: column;
		align-items: stretch;
	}

	/* `inline-size` said outright: only a tile with a cover is stretched by its picture. */
	.art {
		display: grid;
		place-items: center;
		inline-size: 100%;
		block-size: var(--folder-art);
		border-radius: var(--radius-md);
		overflow: hidden;
		background: var(--sift-surface-3);
		color: var(--sift-ink-3);
	}

	.art img {
		inline-size: 100%;
		block-size: 100%;
		object-fit: cover;
	}

	/* The name and its marks: the body line is taller than the 16px marks, so a foot with marks
	   is as tall as one without and every hover wash is one size. */
	.foot {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	/* NOT `flex: 1`, which would push the sharing mark away from its folder. */
	.what {
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	/* One figure in the hover label: a snippet carries the scope of the file it is written in,
	   so this reaches the portalled bubble. */
	.tally {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		font: var(--text-data);
		color: var(--sift-ink-2);
	}
</style>
