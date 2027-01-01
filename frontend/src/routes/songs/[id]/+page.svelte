<script lang="ts">
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import { coverBody, type Frame, type CoverMore } from '$lib/entity/cover-frame';
	import { leaveFor } from '$lib/shell/navigation.svelte';
	import { stillHere } from '$lib/shell/still-here';
	import { deleteFromPage } from '$lib/entity/delete-from-page';
	import { goto } from '$app/navigation';
	import { page } from '$app/state';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import PickPicture from '$lib/components/entity/PickPicture.svelte';
	import MergeEntities from '$lib/components/entity/MergeEntities.svelte';
	import { makerOf, type Maker } from '$lib/entity/enrich.svelte';
	import HeaderSkeleton from '$lib/components/common/HeaderSkeleton.svelte';
	import DetailLoading from '$lib/components/entity/DetailLoading.svelte';
	import EntityHeader from '$lib/components/entity/EntityHeader.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import { askForThing } from '$lib/swap/ask.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageAbove from '$lib/components/shell/PageAbove.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import RecordForm from '$lib/components/record/RecordForm.svelte';
	import RecordSummary from '$lib/components/record/RecordSummary.svelte';
	import RecordFacts from '$lib/components/entity/RecordFacts.svelte';
	import RecordView from '$lib/components/record/RecordView.svelte';
	import EntityTabs from '$lib/components/entity/EntityTabs.svelte';
	import PickedFilter from '$lib/components/entity/PickedFilter.svelte';
	import { picksOf, tabsCarryingPicks, narrowedFilesTotal } from '$lib/components/entity/picks';
	import EntityHistory from '$lib/components/entity/EntityHistory.svelte';
	import RelatedWall from '$lib/components/entity/RelatedWall.svelte';
	import TabHold, { wallOfTab } from '$lib/components/entity/TabHold.svelte';
	import {
		showing as chosenTab,
		iconOf,
		tabsFor,
		type RelatedKind,
		TabCounts,
		TabWords
	} from '$lib/entity/related.svelte';
	import WallControls from '$lib/components/entity/WallControls.svelte';
	import { emptyWallSays } from '$lib/components/shell/wall-words';
	import { api } from '$lib/api/client';
	import { recorded, reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { EntitySubject } from '$lib/entity/subject.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { songs } from '$lib/entity/songs.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { toasts } from '$lib/shell/toasts.svelte';
	import type { components } from '$lib/api/schema';
	import { filesSized, sizeOf } from '$lib/entity/entity-counts';
	import { glyphOf } from '$lib/entity/entity-picture';
	import SongArtists from '$lib/components/entity/SongArtists.svelte';
	import ArtistRenameDialog from '$lib/components/entity/ArtistRenameDialog.svelte';
	import ShareDialog from '$lib/components/ShareDialog.svelte';
	import type { ShareTarget } from '$lib/library/sharing';
	import { setHidden } from '$lib/library/hiding';
	import EntityDropZone from '$lib/components/entity/EntityDropZone.svelte';
	import { vault } from '$lib/shell/vault.svelte';

	type Song = Pick<
		components['schemas']['SongSummary'],
		| 'id'
		| 'name'
		| 'cover_asset_id'
		| 'cover_upload_id'
		| 'cover_at_ms'
		| 'cover_frame'
		| 'art'
		| 'item_count'
		| 'size_bytes'
		| 'notes'
		| 'favorite'
		| 'rating'
		| 'o_count'
		| 'artists'
		| 'vault'
	>;

	const MUSIC = iconOf('song');

	const songId = $derived(page.params.id ?? '');
	const here = stillHere(() => songId);
	const HISTORY = 'history';

	const asked = $derived(page.url.searchParams.get('show'));
	const showingHistory = $derived(asked === HISTORY);
	const shown = $derived<RelatedKind>(chosenTab('song', asked));
	const fileWords = new TabWords();

	const subject = new EntitySubject<Song>((id) => api.get<Song>(`/songs/${id}`));
	subject.follow(() => songId);
	const song = $derived(subject.value);

	const recordValues = $derived({
		name: song?.name ?? '',
		details: song?.notes ?? '',
		artists: (song?.artists ?? []).map((one) => one.name)
	});
	let confirmDelete = $state(false);
	let mergeOpen = $state(false);
	let merging = '';
	let confirmVault = $state(false);

	let shareOpen = $state(false);
	const shareTarget = $derived<ShareTarget | null>(
		song ? { type: 'song', id: song.id, label: song.name } : null
	);

	const counts = new TabCounts();
	let editing = $state(false);

	const options = $derived<Verb[]>([
		...(session.isAdmin
			? [
					{
						id: 'share',
						label: 'Edit sharing',
						icon: 'group' as const,
						run: () => (shareOpen = true)
					},
					{
						id: 'merge',
						label: 'Merge into\u2026',
						icon: 'merge' as const,
						run: () => {
							merging = songId;
							mergeOpen = true;
						}
					},
					{
						id: 'delete',
						label: 'Delete',
						icon: 'delete' as const,
						destructive: true,
						run: () => (confirmDelete = true)
					}
				]
			: askForThing(false, 'song', song)),
		song?.vault
			? {
					id: 'unhide',
					label: 'Unhide',
					icon: 'visibility' as const,
					run: () => void reveal()
				}
			: {
					id: 'hide',
					label: 'Hide',
					icon: 'visibility_off' as const,
					run: () => (confirmVault = true)
				}
	]);

	const hiddenAs = $derived({
		noun: 'Song',
		stays: vault.unlocked,
		named: (one: string) => (song ? thing('song', one, song.name) : undefined),
		set: (one: string, flag: boolean) =>
			api.put<void>(`/songs/${one}/vault`, { body: { vault: flag } })
	});

	async function conceal() {
		if (!song) return;
		const one = song.id;
		const moved = await setHidden([one], true, hiddenAs);
		if (moved.length > 0 && here(one)) await leaveFor('/songs');
	}

	async function reveal() {
		if (!song) return;
		const one = song.id;
		const moved = await setHidden([one], false, hiddenAs);
		if (moved.length > 0) subject.amend(one, { vault: false });
	}
	let pickingPicture = $state(false);

	let madeBy = $state<Maker | null>(null);
	let madeByFor = $state('');
	$effect(() => {
		const one = songId;
		if (!one || madeByFor === one) return;
		madeByFor = one;
		void makerOf('song', one).then((held) => {
			if (madeByFor === one) madeBy = held;
		});
	});

	async function saveRecord(draft: Record<string, unknown>) {
		if (!song) return;
		const one = song;
		const wanted = String(draft.name ?? '').trim() || one.name;
		if (wanted !== one.name) {
			subject.value = await api.put<Song>(`/songs/${one.id}`, { body: { name: wanted } });
		}
		const notes = String(draft.details ?? '').trim() || null;
		if (notes !== (one.notes ?? null)) {
			subject.value = await api.put<Song>(`/songs/${one.id}/notes`, { body: { notes } });
		}
		const names = artistsOf(draft.artists);
		if (names.join('\n') !== (one.artists ?? []).map((artist) => artist.name).join('\n')) {
			subject.value = await api.put<Song>(`/songs/${one.id}/artists`, { body: { names } });
		}
		if (here.about(one.id)) editing = false;
		toasts.show('Details saved', { tone: 'success' });
	}

	function artistsOf(value: unknown): string[] {
		const listed = Array.isArray(value) ? value.map((one) => String(one).trim()) : [];
		const seen = new Set<string>();
		return listed.filter((one) => {
			const key = one.toLowerCase();
			if (!one || seen.has(key)) return false;
			seen.add(key);
			return true;
		});
	}

	$effect(() => counts.follow('song', songId));
	reloadOnLibraryChange(() => counts.refresh());

	let narrowedFiles = $state<number | null>(null);
	let narrowedAsk = 0;
	$effect(() => {
		const url = page.url;
		const held = song;
		const ask = (narrowedAsk += 1);
		if (!held || picksOf(url).length === 0) {
			narrowedFiles = null;
			return;
		}
		void narrowedFilesTotal(url, { songs: songId }).then((total) => {
			if (ask === narrowedAsk) narrowedFiles = total;
		});
	});

	const tabs = $derived([
		...tabsFor('song', songId, `/songs/${songId}`, {
			...counts.current,
			files: narrowedFiles ?? song?.item_count
		}),
		{
			id: HISTORY,
			label: 'History',
			icon: 'history' as const,
			href: `/songs/${songId}?show=${HISTORY}`,
			count: counts.current.history
		}
	]);

	async function heart(favorite: boolean) {
		if (!song) return;
		try {
			const one = song.id;
			await api.put(`/songs/${one}/favorite`, { body: { favorite } });
			subject.amend(one, { favorite });
		} catch (error) {
			toasts.show("Sift couldn't save your favorite", { tone: 'error', failure: error });
		}
	}

	async function rate(rating: number | null) {
		if (!song) return;
		try {
			const one = song.id;
			await api.put(`/songs/${one}/rating`, { body: { rating } });
			subject.amend(one, { rating });
		} catch (error) {
			toasts.show("Sift couldn't save your rating", { tone: 'error', failure: error });
		}
	}

	const coverOf =
		(one: string) => async (assetId: string | null, atMs: number | null, more?: CoverMore) => {
			subject.value = await api.put<Song>(`/songs/${one}/cover`, {
				body: coverBody(assetId, atMs, more)
			});
		};

	async function useAsCover(
		assetId: string,
		atMs: number | null = null,
		frame: Frame | null = null
	) {
		if (!song) return;
		try {
			subject.value = await api.put<Song>(`/songs/${song.id}/cover`, {
				body: coverBody(assetId, atMs, { frame })
			});
			toasts.show('Cover set', { tone: 'success' });
		} catch (error) {
			toasts.show("Sift couldn't use that picture as the cover", { tone: 'error', failure: error });
		}
	}

	async function uploadCover(file: File) {
		if (!song) return;
		const form = new FormData();
		form.set('file', file);
		subject.value = await api.post<Song>(`/songs/${song.id}/cover-picture`, { body: form });
		toasts.show('Cover set', { tone: 'success' });
	}

	async function takeOff(assetId: string, forget: (id: string) => void) {
		if (!song) return;
		const { id, name: called } = song;
		try {
			await songs.remove(id, [assetId]);
			forget(assetId);
			recorded.changed();
			if (song) subject.amend(id, { item_count: Math.max(0, song.item_count - 1) });
			toasts.show(['Removed from ', thing('song', id, called), ". The file hasn't moved."], {
				tone: 'success'
			});
		} catch (error) {
			toasts.show("Sift couldn't remove that file from this Song", {
				tone: 'error',
				failure: error
			});
		}
	}

	async function remove() {
		await deleteFromPage('song', song, (one) => api.del(`/songs/${one}`), here);
	}

	const crumbs = $derived<Crumb[]>([
		{ label: 'Music', href: '/songs' },
		{ label: song?.name ?? '' }
	]);
</script>

<svelte:head><title>Song</title></svelte:head>

{#if song}
	<EntityDropZone kind="song" id={song.id} name={song.name} />
{/if}

{#if subject.settling}
	<DetailLoading kind="song" icon={MUSIC} {crumbs} />
{:else if subject.unreadable}
	<Problem
		failure={subject.failure}
		message={"Sift couldn't load that Song. Try again in a moment."}
	/>
{:else if !song}
	<Empty scope="page" icon={MUSIC} title="Sift couldn't find that Song">
		It may have been deleted.
	</Empty>
{:else}
	{@const held = song}
	{#snippet tabStrip()}
		{#if counts.answered}
			<EntityTabs
				tabs={tabsCarryingPicks(tabs, page.url)}
				current={showingHistory ? HISTORY : shown}
				label="What to show for {held.name}"
			/>
		{:else}
			<HeaderSkeleton look="tabs" />
		{/if}
		<PickedFilter />
	{/snippet}

	{#snippet identity()}
		<EntityHeader
			{options}
			optionIds={[songId]}
			bind:editing
			icon={MUSIC}
			glyph={glyphOf('song')}
			kind="song"
			mayEdit={session.isAdmin}
			name={held.name}
			onpicture={() => (pickingPicture = true)}
			oncover={coverOf(songId)}
			coverHref={`/songs/${songId}`}
			coverAssetId={held.cover_asset_id}
			coverUploadId={held.cover_upload_id}
			coverAtMs={held.cover_at_ms}
			coverFrame={held.cover_frame}
			art={held.art}
			counts={`On ${filesSized(held.item_count, sizeOf(held))}`}
			oCount={held.o_count}
			favorite={held.favorite}
			rating={held.rating}
			onfavorite={(next) => heart(next)}
			onrate={(next) => rate(next)}
			{madeBy}
		>
			{#snippet summary()}
				<SongArtists artists={held.artists ?? []} size="page" />
				<RecordSummary subject="song" label="About {held.name}" values={recordValues} />
			{/snippet}

			{#snippet facts()}
				<RecordFacts subject="song" label="Facts about {held.name}" values={recordValues} />
			{/snippet}

			{#snippet record()}
				<RecordView subject="song" label="More about {held.name}" values={recordValues} />
			{/snippet}
		</EntityHeader>
	{/snippet}

	{#snippet editing_form()}
		<RecordForm
			subject="song"
			label="Editing {held.name}"
			values={recordValues}
			onsave={saveRecord}
			oncancel={() => (editing = false)}
		/>
	{/snippet}

	{#if editing}
		<PageFrame header={identity}>
			{#snippet children()}
				{@render editing_form()}
			{/snippet}
		</PageFrame>
	{:else if showingHistory}
		<EntityHistory
			{crumbs}
			{identity}
			tabs={tabStrip}
			subject="song"
			id={songId}
			name={held.name}
		/>
	{:else}
		<TabHold tab={shown} wallOf={wallOfTab}>
			{#snippet surface(tab, arrived)}
				{#if tab === 'files'}
					<AssetGrid
						oncount={arrived}
						query={{ songs: songId }}
						title="Files"
						titleLevel={2}
						beside={tabStrip}
						titleHidden
						above={identity}
						{crumbs}
						empty={emptyWallSays('files', fileWords.asked, false, 'No files have this Song yet.')}
						pinnable
						menuExtraGrouped
					>
						{#snippet tools()}
							<WallControls
								noun="file"
								plural="files"
								bind:term={fileWords.term}
								onsettled={(typed) => fileWords.write(typed)}
							/>
						{/snippet}
						{#snippet menuExtra(item, grid)}
							{#if session.isAdmin}
								<ContextMenuGroup>
									<ContextMenuItem
										label="Remove from this Song"
										icon="close"
										onselect={() => void takeOff(item.id, grid.forget)}
									/>
								</ContextMenuGroup>
								<ContextMenuGroup>
									<ContextMenuItem
										label="Choose as this Song's cover"
										icon={MUSIC}
										onselect={() => void useAsCover(item.id)}
									/>
								</ContextMenuGroup>
							{/if}
						{/snippet}
					</AssetGrid>
				{:else}
					<RelatedWall
						on="song"
						id={songId}
						named={held.name}
						showing={tab}
						title={tabs.find((one) => one.id === tab)?.label ?? ''}
						icon={tabs.find((one) => one.id === tab)?.icon ?? 'browse'}
						beside={tabStrip}
						titleHidden
						above={identity}
						{crumbs}
						oncount={(total, searched) => {
							if (!searched) counts.saw(tab, total);
							arrived();
						}}
					/>
				{/if}
			{/snippet}
		</TabHold>
	{/if}

	<ConfirmDialog
		bind:open={confirmVault}
		title={`Hide "${held.name}"?`}
		consequence={"This hides the Song and its files from every page, count and search in your library. To see them again, unlock Hidden with your PIN. This doesn't affect what other users can see."}
		confirmLabel="Hide"
		onconfirm={conceal}
	/>

	<ConfirmDialog
		bind:open={confirmDelete}
		title={`Delete "${held.name}"?`}
		consequence="This removes the Song from its files. It doesn't delete the files or their music fingerprints."
		confirmLabel="Delete"
		onconfirm={remove}
	/>
{/if}

<ShareDialog bind:open={shareOpen} targets={shareTarget ? [shareTarget] : []} />
<ArtistRenameDialog />

{#if song}
	<MergeEntities
		people={[{ id: song.id, name: song.name, files: song.item_count }]}
		kind="song"
		withButton={false}
		bind:open={mergeOpen}
		onmerged={(into) => {
			if (here(merging)) void goto(`/songs/${into}`);
		}}
	/>
{/if}

{#if song}
	<PickPicture
		bind:open={pickingPicture}
		name={song.name}
		query={{ songs: songId }}
		current={song.cover_asset_id}
		onpick={useAsCover}
		onupload={uploadCover}
	/>
{/if}
