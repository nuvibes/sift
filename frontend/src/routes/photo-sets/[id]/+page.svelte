<script lang="ts">
	/* One photo set: its cover and name, the pictures in it, and what else those pictures reach. */
	import type { Crumb } from '$lib/components/common';
	import { coverBody, type Frame, type CoverMore } from '$lib/entity/cover-frame';
	import { stillHere } from '$lib/shell/still-here';
	import { deleteFromPage } from '$lib/entity/delete-from-page';
	import { page } from '$app/state';
	import {
		Button,
		ConfirmDialog,
		ContextMenuGroup,
		ContextMenuItem,
		Empty,
		Field,
		Problem
	} from '$lib/components/common';
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import PickPicture from '$lib/components/entity/PickPicture.svelte';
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
	import { narrowedFilesTotal, picksOf, tabsCarryingPicks } from '$lib/components/entity/picks';
	import EntityHistory from '$lib/components/entity/EntityHistory.svelte';
	import RelatedWall from '$lib/components/entity/RelatedWall.svelte';
	import TabHold, { wallOfTab } from '$lib/components/entity/TabHold.svelte';
	import ShareDialog from '$lib/components/ShareDialog.svelte';
	import type { ShareTarget } from '$lib/library/sharing';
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
	import { toasts } from '$lib/shell/toasts.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import type { components } from '$lib/api/schema';
	import EntityDropZone from '$lib/components/entity/EntityDropZone.svelte';
	import { setCountSaid } from '$lib/entity/photo-set-count';

	type PhotoSet = Pick<
		components['schemas']['PhotoSetSummary'],
		| 'id'
		| 'name'
		| 'cover_asset_id'
		| 'cover_upload_id'
		| 'cover_at_ms'
		| 'cover_frame'
		| 'art'
		| 'item_count'
		| 'origin'
		| 'origin_url'
		| 'notes'
		| 'favorite'
		| 'rating'
		| 'o_count'
	> &
		Partial<Pick<components['schemas']['PhotoSetSummary'], 'filling' | 'size_bytes'>>;

	const setId = $derived(page.params.id ?? '');
	const here = stillHere(() => setId);
	/* History has no wall behind it, so it is kept out of `tabsFor`. */
	const HISTORY = 'history';

	const asked = $derived(page.url.searchParams.get('show'));
	const showingHistory = $derived(asked === HISTORY);
	const shown = $derived<RelatedKind>(chosenTab('photo_set', asked));
	const fileWords = new TabWords();

	/* The subject, and the three flags that go with fetching it, shared with every other entity
	 * detail page rather than written out here. */
	const subject = new EntitySubject<PhotoSet>((id) => api.get<PhotoSet>(`/photo-sets/${id}`));
	subject.follow(() => setId);
	/* Read through a `const` so the markup keeps its narrowing (see the person page). */
	const set = $derived(subject.value);

	/* The two boxes the rename and the notes are typed into, kept in step with whatever is on
	   screen. */
	$effect(() => {
		renamed = set?.name ?? '';
		noted = set?.notes ?? '';
	});

	/* Everything the record is made of, in one place: the summary under the name, the panel
	   beside it and the form are three surfaces over the same facts. */
	const recordValues = $derived({
		name: set?.name ?? '',
		details: set?.notes ?? '',
		origin_url: set?.origin_url ? [{ url: set.origin_url }] : []
	});
	let renamed = $state('');
	let noted = $state('');
	let busy = $state(false);
	let confirmDelete = $state(false);

	/* Sharing a set shares its pictures, and keeps doing so as more of them arrive, which is the
	   point of sharing a subject rather than a folder: it reaches next month's pictures without
	   anybody going back to it. */
	let shareOpen = $state(false);
	const shareTarget = $derived<ShareTarget | null>(
		set ? { type: 'photo_set', id: set.id, label: set.name } : null
	);
	/* The numbers beside the tab words. */
	const counts = new TabCounts();
	let editing = $state(false);

	/* What this page can do to this album, behind the one door every entity page wears. */
	const options = $derived<Verb[]>(
		session.isAdmin
			? [
					{
						id: 'share',
						label: 'Edit sharing',
						icon: 'group' as const,
						run: () => (shareOpen = true)
					},
					{
						id: 'delete',
						label: 'Delete',
						icon: 'delete' as const,
						destructive: true,
						run: () => (confirmDelete = true)
					}
				]
			: askForThing(false, 'photo_set', set)
	);
	/** Whether the picture chooser is open. Opened by the pencil on the cover. */
	let pickingPicture = $state(false);

	/* WHO MADE IT, for the line under the name. */
	let madeBy = $state<Maker | null>(null);
	let madeByFor = $state('');
	$effect(() => {
		const one = setId;
		if (!one || madeByFor === one) return;
		madeByFor = one;
		void makerOf('photo_set', one).then((held) => {
			if (madeByFor === one) madeBy = held;
		});
	});

	/** The whole record, saved once. The name and the details go to two routes because they are two
	 *  routes; what changed is what is sent. */
	async function saveRecord(draft: Record<string, unknown>) {
		if (!set) return;
		/* Held from the press: the page may be on another Photo Set before the last write goes. */
		const one = set;
		const wanted = String(draft.name ?? '').trim() || one.name;
		if (wanted !== one.name) {
			subject.value = await api.put<PhotoSet>(`/photo-sets/${one.id}`, { body: { name: wanted } });
		}
		const notes = String(draft.details ?? '').trim() || null;
		if (notes !== (one.notes ?? null)) {
			subject.value = await api.put<PhotoSet>(`/photo-sets/${one.id}/notes`, { body: { notes } });
		}
		if (here.about(one.id)) editing = false;
		toasts.show('Details saved', { tone: 'success' });
	}

	$effect(() => counts.follow('photo_set', setId));
	/* The strip's numbers follow the library as its walls do: History has no wall to report one. */
	reloadOnLibraryChange(() => counts.refresh());

	/* How many files the Files tab holds while picks filter it (null: nothing picked). */
	let narrowedFiles = $state<number | null>(null);
	let narrowedAsk = 0;
	$effect(() => {
		const url = page.url;
		const subject = set;
		const ask = (narrowedAsk += 1);
		if (!subject || picksOf(url).length === 0) {
			narrowedFiles = null;
			return;
		}
		void narrowedFilesTotal(url, { photo_sets: setId, photo_set: setId }).then((total) => {
			if (ask === narrowedAsk) narrowedFiles = total;
		});
	});

	const tabs = $derived([
		...tabsFor('photo_set', setId, `/photo-sets/${setId}`, {
			...counts.current,
			// The filtered figure while picks are in force, the record's own otherwise. See `narrowedFilesTotal`.
			files: narrowedFiles ?? set?.item_count
		}),
		/* And it wears its number: the strip is a MAP of what this page can show, and one bare
		   word on a row of numbered ones reads as a tab nobody has looked at yet. */
		{
			id: HISTORY,
			label: 'History',
			icon: 'history' as const,
			href: `/photo-sets/${setId}?show=${HISTORY}`,
			count: counts.current.history
		}
	]);

	/* This account's own opinion of the set, not the set's. */
	async function heart(favorite: boolean) {
		if (!set) return;
		try {
			const one = set.id;
			await api.put(`/photo-sets/${one}/favorite`, { body: { favorite } });
			subject.amend(one, { favorite });
		} catch (error) {
			toasts.show("Your favorite couldn't be saved", { tone: 'error', failure: error });
		}
	}

	async function rate(rating: number | null) {
		if (!set) return;
		try {
			const one = set.id;
			await api.put(`/photo-sets/${one}/rating`, { body: { rating } });
			subject.amend(one, { rating });
		} catch (error) {
			toasts.show("Your rating couldn't be saved", { tone: 'error', failure: error });
		}
	}

	async function rename(event: SubmitEvent) {
		event.preventDefault();
		if (!set || busy) return;
		busy = true;
		try {
			subject.value = await api.put<PhotoSet>(`/photo-sets/${set.id}`, {
				body: { name: renamed.trim() }
			});
			toasts.show('Photo Set renamed', { tone: 'success' });
		} catch (error) {
			toasts.show("That Photo Set couldn't be renamed", { tone: 'error', failure: error });
		} finally {
			busy = false;
		}
	}

	/* What somebody wrote about the set. */
	async function saveNotes(event: SubmitEvent) {
		event.preventDefault();
		if (!set || busy) return;
		busy = true;
		try {
			const held = noted.trim();
			subject.value = await api.put<PhotoSet>(`/photo-sets/${set.id}/notes`, {
				body: { notes: held || null }
			});
			toasts.show('Notes saved', { tone: 'success' });
		} catch (error) {
			toasts.show("The notes couldn't be saved", { tone: 'error', failure: error });
		} finally {
			busy = false;
		}
	}

	/* The cover, chosen from the set itself, which is the only place it can honestly be chosen
	   from, since a cover is a picture of what is inside. */
	/* Bound to its own id: the header's Undo may be pressed once another Photo Set is on screen. */
	const coverOf =
		(one: string) => async (assetId: string | null, atMs: number | null, more?: CoverMore) => {
			subject.value = await api.put<PhotoSet>(`/photo-sets/${one}/cover`, {
				body: coverBody(assetId, atMs, more)
			});
		};

	async function useAsCover(
		assetId: string,
		atMs: number | null = null,
		frame: Frame | null = null
	) {
		if (!set) return;
		try {
			subject.value = await api.put<PhotoSet>(`/photo-sets/${set.id}/cover`, {
				body: coverBody(assetId, atMs, { frame })
			});
			toasts.show('Cover set', { tone: 'success' });
		} catch (error) {
			toasts.show("That picture couldn't be used as the cover", { tone: 'error', failure: error });
		}
	}

	/* A picture from OUTSIDE the album, which is the one thing "chosen from the set itself"
	   above could not answer: an album may have no single picture that stands for it. */
	async function uploadCover(file: File) {
		if (!set) return;
		const form = new FormData();
		form.set('file', file);
		subject.value = await api.post<PhotoSet>(`/photo-sets/${set.id}/cover-picture`, { body: form });
		toasts.show('Cover set', { tone: 'success' });
	}

	/* Taking a picture out of the set. It leaves the grouping and stays exactly where it is on
	   disk, which is what the wording has to say. */
	async function takeOut(assetId: string, forget: (id: string) => void) {
		if (!set) return;
		const { id, name: called } = set;
		try {
			await api.post(`/photo-sets/${id}/items`, {
				query: { remove: true },
				body: { asset_ids: [assetId] }
			});
			forget(assetId);
			// The set's History thread records this, so it is told immediately, as every other
			// write in this tab that a history shows does.
			recorded.changed();
			if (set) subject.amend(id, { item_count: Math.max(0, set.item_count - 1) });
			toasts.show(['Removed from ', thing('photo_set', id, called), ". The file hasn't moved."], {
				tone: 'success'
			});
		} catch (error) {
			toasts.show("That picture couldn't be removed from this Photo Set", {
				tone: 'error',
				failure: error
			});
		}
	}

	async function remove() {
		await deleteFromPage('photo_set', set, (one) => api.del(`/photo-sets/${one}`), here);
	}
	/* The trail, handed to whichever grid is showing and drawn by the frame's band above the
	   identity band: the same trail on every tab of this page. */
	const crumbs = $derived<Crumb[]>([
		{ label: 'Photo Sets', href: '/photo-sets' },
		{ label: set?.name ?? '' }
	]);
</script>

<svelte:head><title>Photo Set</title></svelte:head>

<!-- A link dropped anywhere on this page is fetched and filed under it, exactly as one
     dropped on its card on the wall is. Only while there IS one: a page still settling
     has no id to aim at. See `EntityDropZone`. -->
{#if set}
	<EntityDropZone kind="photo_set" id={set.id} name={set.name} />
{/if}

{#if subject.settling}
	<DetailLoading kind="photo_set" icon={iconOf('photo_set')} {crumbs} />
{:else if subject.unreadable}
	<Problem
		failure={subject.failure}
		message="That Photo Set couldn't be loaded, but nothing is deleted. Try again in a moment."
	/>
{:else if !set}
	<Empty scope="page" icon="photo_library" title="That Photo Set isn't here">
		It may have been deleted.
	</Empty>
{:else}
	{@const shot = set}
	{#snippet tabStrip()}
		<!-- Drawn with its numbers, so a number landing never widens a tab under the hand. -->
		{#if counts.answered}
			<EntityTabs
				tabs={tabsCarryingPicks(tabs, page.url)}
				current={showingHistory ? HISTORY : shown}
				label="What to show for {shot.name}"
			/>
		{:else}
			<HeaderSkeleton look="tabs" />
		{/if}
		<!-- The cards picked on the tabs, counted, and the press that filters the Files tab to
		     them. Draws nothing while nothing is picked. See `picks.ts`. -->
		<PickedFilter />
	{/snippet}

	{#snippet identity()}
		<EntityHeader
			{options}
			optionIds={[setId]}
			bind:editing
			icon={iconOf('photo_set')}
			kind="photo_set"
			mayEdit={session.isAdmin}
			name={shot.name}
			onpicture={() => (pickingPicture = true)}
			oncover={coverOf(setId)}
			coverHref={`/photo-sets/${setId}`}
			coverAssetId={shot.cover_asset_id}
			coverUploadId={shot.cover_upload_id}
			coverAtMs={shot.cover_at_ms}
			coverFrame={shot.cover_frame}
			art={shot.art}
			counts={setCountSaid(shot)}
			oCount={shot.o_count}
			favorite={shot.favorite}
			rating={shot.rating}
			onfavorite={(next) => heart(next)}
			onrate={(next) => rate(next)}
			{madeBy}
		>
			{#snippet summary()}
				<RecordSummary subject="photo_set" label="About {shot.name}" values={recordValues} />
			{/snippet}

			{#snippet facts()}
				<RecordFacts subject="photo_set" label="Facts about {shot.name}" values={recordValues} />
			{/snippet}

			{#snippet record()}
				<RecordView subject="photo_set" label="More about {shot.name}" values={recordValues} />
			{/snippet}
		</EntityHeader>
	{/snippet}

	{#snippet editing_form()}
		<RecordForm
			subject="photo_set"
			label="Editing {shot.name}"
			values={{ ...recordValues, origin_url: shot.origin_url ? [shot.origin_url] : [] }}
			onsave={saveRecord}
			oncancel={() => (editing = false)}
		/>
	{/snippet}

	{#if editing}
		<!-- Editing takes the page. See the person's, which explains why. -->
		<PageFrame header={identity}>
			{#snippet children()}
				{@render editing_form()}
			{/snippet}
		</PageFrame>
	{:else if showingHistory}
		<!-- The thread, in the frame every other screen uses. -->
		<!-- History draws the identity and the tab strip in the shape every other tab does
		     (`PageAbove`, then the strip as the heading row), so the strip stands at one height
		     on every tab. -->
		<EntityHistory
			{crumbs}
			{identity}
			tabs={tabStrip}
			subject="photo_set"
			id={setId}
			name={shot.name}
		/>
	{:else}
		<TabHold tab={shown} wallOf={wallOfTab}>
			{#snippet surface(tab, arrived)}
				{#if tab === 'files'}
					<AssetGrid
						oncount={arrived}
						query={{ photo_sets: setId, photo_set: setId }}
						title="Pictures"
						titleLevel={2}
						beside={tabStrip}
						titleHidden
						above={identity}
						{crumbs}
						empty={emptyWallSays(
							'pictures',
							fileWords.asked,
							false,
							'This Photo Set has no pictures yet.'
						)}
						pinnable
						menuExtraGrouped
					>
						{#snippet tools()}
							<WallControls
								noun="picture"
								plural="pictures"
								bind:term={fileWords.term}
								onsettled={(typed) => fileWords.write(typed)}
							/>
						{/snippet}
						{#snippet menuExtra(item, grid)}
							<!-- The two things this screen can do to a picture that the grid knows nothing about.
						     Admin only, because both change what everybody sees: the cover is the set's face,
						     and membership is what the set IS. -->
							{#if session.isAdmin}
								<!-- Two parts of the menu, in its order: filing (what the set holds), then
							     changing the set (its face). -->
								<ContextMenuGroup>
									<ContextMenuItem
										label="Remove from this Photo Set"
										icon="close"
										onselect={() => void takeOut(item.id, grid.forget)}
									/>
								</ContextMenuGroup>
								<ContextMenuGroup>
									<ContextMenuItem
										label="Choose as this Photo Set's cover"
										icon="photo_library"
										onselect={() => void useAsCover(item.id)}
									/>
								</ContextMenuGroup>
							{/if}
						{/snippet}
					</AssetGrid>
				{:else}
					<RelatedWall
						on="photo_set"
						id={setId}
						named={set.name}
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

	{#if shareTarget}
		<ShareDialog bind:open={shareOpen} targets={[shareTarget]} />
	{/if}

	<ConfirmDialog
		bind:open={confirmDelete}
		title={`Delete "${shot.name}"?`}
		consequence="The pictures stay exactly where they are on disk. Only the grouping is deleted, and you can't undo the deletion."
		confirmLabel="Delete"
		onconfirm={remove}
	/>
{/if}

<!-- The pencil's sheet. The same files this page's own wall shows, and the same route the
     right-click menu already writes through: one way to set a cover, reached from two places. -->
{#if set}
	<PickPicture
		bind:open={pickingPicture}
		name={set.name}
		query={{ photo_sets: setId, photo_set: setId }}
		current={set.cover_asset_id}
		onpick={useAsCover}
		onupload={uploadCover}
	/>
{/if}

<style>
</style>
