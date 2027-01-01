<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import Scroller from '$lib/components/common/Scroller.svelte';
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
	import FileVerbs from '$lib/components/common/FileVerbs.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { Selection } from '$lib/components/common/selection.svelte';
	import { filesUnder, namingFolder, overFolder } from '$lib/library/folder-add-to';
	import type { Folder } from '$lib/library/tree';
	import type { components } from '$lib/api/schema';
	import { GREYED } from '$lib/tips/greyed';

	export type FolderView = 'list' | 'columns' | 'thumbs';

	interface Props {
		here?: string | null;
		onmove?: (folderId: string | null) => void;
		ontrail?: (steps: { id: string; name: string }[]) => void;
		view?: FolderView;
		whole?: boolean;
		oncount?: (total: number) => void;
		onlisted?: (folderIds: string[]) => void;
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

	const shape = $derived(view === 'thumbs' ? 'tile' : 'row');

	const artHeight = $derived(gridSize.step === null ? null : `${gridSize.step}px`);

	let folders = $state<Folder[]>([]);
	let loaded = $state(false);
	let failed = $state(false);
	let failure: unknown = $state(null);
	const covers = new SvelteMap<string, string | null>();
	const asked = new Set<string>();
	const nearTiles = new SvelteSet<string>();

	onMount(() => void load());

	reloadOnLibraryChange(() => {
		void load();
		void loadZips(here);
	});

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
			if (ticket === zipsReading) zips = [];
		}
	}

	let reading = 0;

	async function load() {
		const ticket = ++reading;
		talliesAsked.clear();
		try {
			const answer = await api.get<components['schemas']['FoldersView']>('/library/folders');
			if (ticket !== reading) return;
			if (!loaded || failed || JSON.stringify(answer.folders) !== JSON.stringify(folders))
				folders = answer.folders;
			failed = false;
		} catch (error) {
			if (ticket !== reading) return;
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

	const children = $derived(
		folders
			.filter((folder) => {
				const parent = folder.parent_id ?? null;
				if (parent === here) return true;
				return here === null && parent !== null && !byId.has(parent);
			})
			.slice()
			.sort(inOrder)
	);

	function inOrder(one: Folder, other: Folder): number {
		const byName = one.name.localeCompare(other.name, undefined, { sensitivity: 'base' });
		if (sort === 'name_za') return -byName;
		if (sort === 'name_az') return byName;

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

	let ordering = $state(new SvelteMap<string, components['schemas']['FolderFacts']>());

	$effect(() => {
		const needed = sort !== 'name_az' && sort !== 'name_za';
		const parent = here;
		if (!needed) return;
		void loadFacts(parent, sort === 'newest' || sort === 'oldest');
	});

	async function loadFacts(parent: string | null, newest: boolean): Promise<void> {
		if (!session.isAdmin) return;
		try {
			const said = await api.get<components['schemas']['FoldersFacts']>('/library/folders/facts', {
				query: { ...(parent === null ? {} : { parent }), ...(newest ? { newest } : {}) }
			});
			if (here !== parent) return;
			const next = new SvelteMap<string, components['schemas']['FolderFacts']>();
			for (const one of said.folders) next.set(one.id, one);
			ordering = next;
		} catch {}
	}

	const trail = $derived.by(() => {
		const path: Folder[] = [];
		let walk = current;
		while (walk) {
			path.unshift(walk);
			walk = walk.parent_id ? (byId.get(walk.parent_id) ?? null) : null;
		}
		return path;
	});

	$effect(() => {
		ontrail?.(trail.map((step) => ({ id: step.id, name: step.name })));
	});

	$effect(() => {
		if (loaded) oncount?.(children.length);
	});

	$effect(() => {
		if (loaded) onlisted?.(children.map((folder) => folder.id));
	});

	function nameFor(folder: Folder): string {
		return folder.id;
	}

	export function newFolder(): void {
		askToMake();
	}

	export function showProperties(): void {
		if (current) void properties?.askAboutProperties(current);
	}

	const picks = new BrowseFolderPicks({
		folder: (id) => byId.get(id),
		zip: (id) => zipByKey.get(id),
		drawn: () => [...children.map((folder) => folder.id), ...zips.map(zipKey)],
		share: (picked) => sheets?.share(picked),
		reload: async () => {
			await Promise.all([load(), loadZips(here)]);
		}
	});

	$effect(() => {
		const here = [...children.map((folder) => folder.id), ...zips.map(zipKey)];
		untrack(() => picks.selection.retain(here));
	});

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

	export const groundMarks = () =>
		current && session.isAdmin ? folderMarks(current, () => void load()) : undefined;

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
			tallies.set(folder.id, null);
		}
	}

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

	async function coverFor(folder: Folder): Promise<void> {
		if (asked.has(folder.id)) return;
		asked.add(folder.id);
		try {
			const page = await api.get<components['schemas']['AssetPageResponse']>('/assets', {
				query: { in: nameFor(folder), limit: '1', counted: 'false' }
			});
			const first = page.items.find((item) => item.thumb && !item.concealed);
			covers.set(folder.id, first ? thumbUrl(first) : null);
		} catch {
			covers.set(folder.id, null);
		}
	}

	$effect(() => {
		if (view !== 'thumbs') return;
		for (const folder of children) if (nearTiles.has(folder.id)) void coverFor(folder);
	});

	const library = new Library();
	let asking = $state<'make' | 'rename' | null>(null);
	let subject = $state<Folder | null>(null);
	let typed = $state('');
	let refusal = $state<string | null>(null);
	let movingOpen = $state(false);
	let relocating = $state<Folder | null>(null);
	let relocatingOpen = $state(false);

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
			if (folder === null) {
				refusal = 'Open the location for the new folder first, then click Create folder again.';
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

	let deleting = $state<Folder | null>(null);
	let deleteOpen = $state(false);

	let deletingCount = $state<components['schemas']['FolderProperties'] | null>(null);

	async function askToDelete(folder: Folder) {
		deleting = folder;
		deletingCount = null;
		deleteOpen = true;
		try {
			const said = await propertiesOf(folder, true);
			if (deleting?.id === folder.id) deletingCount = said;
		} catch {}
	}

	async function deleteIt(folder: Folder) {
		const { said, refusal } = await library.deleteFolder(folder.id);
		if (refusal !== null) {
			toasts.show(refusal, { tone: 'error' });
			return;
		}
		if (said === null) return;
		if (said.job_id) {
			toasts.show(
				`Deleting ${folder.name} and ${copiesSaid(said.files, said.copies)}. You can follow it in Activity.`,
				{ tone: 'info' }
			);
			return;
		}
		if (said.left_behind) {
			toasts.show(
				`Deleted ${said.files === 1 && said.copies <= 1 ? 'one file' : copiesSaid(said.files, said.copies)} from ${folder.name}. The folder is still on your disk because it contains files Sift doesn't support.`,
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

<ContextMenu
	triggerClass="band-wrap {whole ? 'as-screen' : 'as-band'}"
	label={current ? current.name : 'Your folders'}
>
	<div class="band" class:whole>
		{#if failed}
			<Problem {failure} message="Sift couldn't load your folders." />
		{:else if !loaded}
			<Loading scope="part"><RowSkeleton rows={6} lines={1} lead="mark" /></Loading>
		{:else if children.length === 0 && here === null}
			<Empty scope="block">
				{session.isAdmin ? 'No folders yet.' : 'No folders have been shared with you yet.'}
			</Empty>
		{:else if children.length > 0 || zips.length > 0}
			{#if whole}
				{@render folderList()}
			{:else}
				<Scroller>
					{@render folderList()}
				</Scroller>
			{/if}
		{/if}
	</div>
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

{#snippet folderRow(folder: Folder)}
	<Pressable
		class={shape}
		feedback="wash"
		radius="md"
		picked={swapMode.on ? swapMode.has('folder', folder.id) : picks.selection.has(folder.id)}
		data-tile-id={folder.id}
		onclick={(event) => {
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
			<span class="art" {@attach whenNear(() => nearTiles.add(folder.id))}>
				{#if nearTiles.has(folder.id) && covers.get(folder.id)}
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
		<span class="foot">
			<span class="what">{folder.name}</span>
			<SharingMark
				what="folder"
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

{#snippet folderMenu(folder: Folder)}
	{@const on = picks.targets(folder.id)}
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

<Modal
	open={asking !== null}
	onOpenChange={(open) => {
		if (!open) asking = null;
	}}
	title={asking === 'rename' ? 'Rename this folder' : 'Create folder'}
	scrolls={false}
	description={asking === 'rename'
		? "Change the folder's name on your disk. Its files keep their Tags, People and ratings."
		: 'Create a folder inside the one you have open. This also creates it on your disk.'}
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

<ConfirmDialog
	bind:open={deleteOpen}
	title="Delete {deleting?.name ?? 'this folder'}?"
	consequence={deletingCount?.copies_on_disk == null
		? "This permanently deletes the folder and all of its files from your disk. They don't go to the Recycle Bin, so you can't restore them."
		: `This permanently deletes ${copiesSaid(Math.min(deletingCount.file_count ?? deletingCount.copies_on_disk, deletingCount.copies_on_disk), deletingCount.copies_on_disk)}${deletingCount.folder_count ? ` and ${countOf(deletingCount.folder_count, 'folder')}` : ''} from your disk. They don't go to the Recycle Bin, so you can't restore them.`}
	confirmLabel="Delete"
	onconfirm={() => {
		const folder = deleting;
		if (folder) void deleteIt(folder);
	}}
/>

<PickDialog
	bind:open={movingOpen}
	title="Move {subject?.name ?? 'this folder'}"
	subject="Move the folder to another location in the same library folder. Its files keep all of their details."
	choices={destinations}
	confirmLabel={() => 'Move folder'}
	onpick={(picked) => void moveTo(picked[0].id)}
/>

<style>
	.band :global(.menu-wrap) {
		min-inline-size: 0;
	}

	.thumbs :global(.menu-wrap) {
		flex: 1;
	}

	:global(.band-wrap) {
		display: block;
		flex: 1;
	}

	:global(.band-wrap.as-band) {
		margin-block-end: calc(var(--page-gap) * -1);
		padding-block-end: var(--page-gap);
	}

	.band {
		display: grid;
		grid-template-rows: minmax(0, auto);
		padding-block-end: var(--space-3);
		margin-inline-start: calc(var(--space-2) * -1);
	}

	.band.whole {
		padding-block-end: 0;
	}

	.band:not(.whole) :global(.scroll-root) {
		max-block-size: 33vh;
	}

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

	.columns {
		columns: 240px;
		column-gap: var(--space-6);
	}

	.columns li {
		break-inside: avoid;
	}

	.thumbs {
		--folder-art: 180px;
		display: grid;
		grid-template-columns: repeat(auto-fill, minmax(var(--folder-art), 1fr));
		gap: var(--space-3);
	}

	.thumbs li {
		flex-direction: column;
		align-items: stretch;
	}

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

	.foot {
		display: flex;
		align-items: center;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.what {
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	.tally {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		font: var(--text-data);
		color: var(--sift-ink-2);
	}
</style>
