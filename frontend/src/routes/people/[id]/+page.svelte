<script lang="ts">
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import type { CoverMore, Frame } from '$lib/entity/cover-frame';
	import { filesSized, joinCounts, sizeOf } from '$lib/entity/entity-counts';
	import { stillMerging } from '$lib/entity/merge.svelte';
	import { imports } from '$lib/library/imports.svelte';
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { leaveFor } from '$lib/shell/navigation.svelte';
	import { stillHere } from '$lib/shell/still-here';
	import { deleteFromPage } from '$lib/entity/delete-from-page';
	import { page } from '$app/state';
	import Button from '$lib/components/common/Button.svelte';
	import Chip from '$lib/components/common/Chip.svelte';
	import ChipRow from '$lib/components/common/ChipRow.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import WaitingForYou from '$lib/components/faces/WaitingForYou.svelte';
	import HeldFaces from '$lib/swap/HeldFaces.svelte';
	import Disagreements from '$lib/components/record/Disagreements.svelte';
	import RecognitionStrength, { startersSay } from '$lib/components/RecognitionStrength.svelte';
	import HeaderSkeleton from '$lib/components/common/HeaderSkeleton.svelte';
	import DetailLoading from '$lib/components/entity/DetailLoading.svelte';
	import EntityHeader from '$lib/components/entity/EntityHeader.svelte';
	import EntityHistory from '$lib/components/entity/EntityHistory.svelte';
	import { waitingText } from '$lib/entity/reconcile.svelte';
	import MergeEntities from '$lib/components/entity/MergeEntities.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import { askForThing } from '$lib/swap/ask.svelte';
	import PickPicture from '$lib/components/entity/PickPicture.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageAbove from '$lib/components/shell/PageAbove.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import RecordForm from '$lib/components/record/RecordForm.svelte';
	import RecordSummary from '$lib/components/record/RecordSummary.svelte';
	import RecordFacts from '$lib/components/entity/RecordFacts.svelte';
	import RecordView from '$lib/components/record/RecordView.svelte';
	import StashBoxIds from '$lib/components/record/StashBoxIds.svelte';
	import EntityTabs from '$lib/components/entity/EntityTabs.svelte';
	import PickedFilter from '$lib/components/entity/PickedFilter.svelte';
	import { narrowedFilesTotal, picksOf, tabsCarryingPicks } from '$lib/components/entity/picks';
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
	import ShareDialog from '$lib/components/ShareDialog.svelte';
	import { setKeptFromSwaps } from '$lib/components/swap/swap';
	import { SwapStanding } from '$lib/components/swap/kept-out.svelte';
	import type { ShareTarget } from '$lib/library/sharing';
	import { people, type Alias, type Link, type Person } from '$lib/people/people.svelte';
	import { UsernamesByCard } from '$lib/people/usernames.svelte';
	import UsernameLines from '$lib/components/entity/UsernameLines.svelte';
	import { libraryChanges, reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { EntitySubject } from '$lib/entity/subject.svelte';
	import { underCover } from '$lib/people/under-cover.svelte';
	import { entityTags } from '$lib/entity/entity-tags.svelte';
	import { fields } from '$lib/entity/records.svelte';
	import LinkToStashBox from '$lib/components/record/LinkToStashBox.svelte';
	import { givenBy, sourcesOf, type Maker, type StashBoxLink } from '$lib/entity/enrich.svelte';
	import {
		EntityEnrichment,
		autoEnrichRows,
		enrichBoxes,
		loadEnrichBoxes,
		sayKeptLocal,
		setKeptLocal
	} from '$lib/entity/enrichment.svelte';
	import { enrichMany } from '$lib/entity/enrich-many.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { thing } from '$lib/components/common/toast-pieces';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { api } from '$lib/api/client';
	import { setHidden } from '$lib/library/hiding';
	import { vault } from '$lib/shell/vault.svelte';
	import type { components } from '$lib/api/schema';
	import EntityDropZone from '$lib/components/entity/EntityDropZone.svelte';
	import { GREYED } from '$lib/tips/greyed';

	const personId = $derived(page.params.id ?? '');
	const here = stillHere(() => personId);

	const HISTORY = 'history';

	const asked = $derived(page.url.searchParams.get('show'));
	const showingHistory = $derived(asked === HISTORY);

	const shown = $derived<RelatedKind>(chosenTab('person', asked));
	const fileWords = new TabWords();

	const usernamesHere = new UsernamesByCard('site_id');

	$effect(() => {
		void libraryChanges.generation;
		const who = personId;
		if (shown !== 'sites' || !who) return;
		untrack(() => void usernamesHere.read({ personId: who }));
	});

	const counts = new TabCounts();
	$effect(() => counts.follow('person', personId));
	reloadOnLibraryChange(() => counts.refresh());

	const disagreeing = $derived(counts.current.disagreements ?? 0);

	let aliases = $state<Alias[]>([]);
	let links = $state<Link[]>([]);
	let busy = $state(false);
	let failed = $state(false);
	let confirmVault = $state(false);
	let agreed = $state(0);
	let starterBoxes = $state<readonly string[] | null>(null);

	let generation = 0;

	let editing = $state(false);
	const subject = new EntitySubject<Person>((id) => people.one(id));
	subject.follow(() => personId);
	const cover = underCover(() => personId);
	const person = $derived(subject.value);

	async function saveRecord(draft: Record<string, unknown>) {
		if (!person) return;
		const one = person;
		const had = tags;
		const wantedName = String(draft.name ?? '').trim() || one.name;
		const wantedNotes = String(draft.details ?? '').trim();
		const wantedAliases = ((draft.aliases as string[]) ?? []).map((one) => one.trim());
		const wantedLinks = ((draft.links as string[]) ?? []).map((one) => one.trim());
		subject.value = await people.update(
			one.id,
			wantedName,
			one.vault,
			wantedNotes || null,
			recordFrom(draft),
			{
				aliases: wantedAliases.filter(Boolean),
				links: wantedLinks.filter(Boolean)
			}
		);
		if (here.about(one.id)) notes = wantedNotes;

		const wantedTags = (draft.tags as { id: string }[] | undefined) ?? [];
		for (const gone of had.filter((tag) => !wantedTags.some((held) => held.id === tag.id))) {
			await entityTags.set('people', one.id, gone.id, false);
		}
		for (const added of wantedTags.filter((tag) => !had.some((held) => held.id === tag.id))) {
			await entityTags.set('people', one.id, added.id, true);
		}

		if (here.about(one.id)) {
			await refreshLists(one.id);
			if (here.about(one.id)) editing = false;
		}
		toasts.show('Details saved', { tone: 'success' });
	}

	let narrowedFiles = $state<number | null>(null);
	let narrowedAsk = 0;
	$effect(() => {
		const url = page.url;
		const subject = person;
		const ask = (narrowedAsk += 1);
		if (!subject || picksOf(url).length === 0) {
			narrowedFiles = null;
			return;
		}
		void narrowedFilesTotal(url, { people: person.id }).then((total) => {
			if (ask === narrowedAsk) narrowedFiles = total;
		});
	});

	const tabs = $derived([
		...tabsFor('person', personId, `/people/${personId}`, {
			...counts.current,
			files: narrowedFiles ?? person?.asset_count
		}),
		{
			id: HISTORY,
			label: 'History',
			icon: 'history' as const,
			href: `/people/${personId}?show=${HISTORY}`,
			count: counts.current.history,
			attention: disagreeing > 0 ? waitingText(disagreeing, counts.boxes) : undefined
		}
	]);

	let shareOpen = $state(false);
	const shareTarget = $derived<ShareTarget | null>(
		person ? { type: 'person', id: person.id, label: person.name } : null
	);

	const tags = $derived(entityTags.items);

	$effect(() => {
		const id = personId;
		entityTags.forget();
		if (id) void entityTags.load('people', id);
	});

	async function heart(favorite: boolean) {
		try {
			const one = personId;
			await people.setFavorite(one, favorite);
			subject.amend(one, { favorite });
		} catch (error) {
			toasts.show("Sift couldn't save your favorite", { tone: 'error', failure: error });
		}
	}

	async function rate(rating: number | null) {
		try {
			const one = personId;
			await people.setRating(one, rating);
			subject.amend(one, { rating });
		} catch (error) {
			toasts.show("Sift couldn't save your rating", { tone: 'error', failure: error });
		}
	}

	async function addTag(tag: { id: string }) {
		try {
			await entityTags.set('people', personId, tag.id, true);
		} catch (error) {
			toasts.show("Sift couldn't add that Tag", { tone: 'error', failure: error });
		}
	}

	async function untag(tagId: string) {
		try {
			await entityTags.set('people', personId, tagId, false);
		} catch (error) {
			toasts.show("Sift couldn't remove that Tag", { tone: 'error', failure: error });
		}
	}

	$effect(() => {
		void libraryChanges.generation;
		void refreshLists(personId);
	});

	async function refreshLists(id: string) {
		if (!id) return;
		const mine = ++generation;
		try {
			const found = await people.aliases(id);
			if (mine !== generation) return;
			aliases = found;
			failed = false;
		} catch {
			if (mine === generation) failed = true;
		}
		try {
			const found = await people.links(id);
			if (mine === generation) links = found;
		} catch {
			if (mine === generation) links = [];
		}
	}

	let notes = $state('');
	let notesFor = $state('');
	let notesLoaded = $state(false);

	let sources = $state<StashBoxLink[]>([]);
	let madeBy = $state<Maker | null>(null);
	let sourcesAsked = 0;
	let lookUpOpen = $state(false);
	let mergeOpen = $state(false);
	let merging = '';

	const enrichment = new EntityEnrichment('person');
	enrichment.follow();
	const enrichState = $derived(enrichment.of(person?.id));
	const enrichRefused = $derived(enrichState?.refused === true);
	const enrichWhy = $derived(enrichState?.why || undefined);
	const enrichKept = $derived(enrichState?.kept_local === true);
	const swaps = new SwapStanding('person');
	const swapKept = $derived(person ? swaps.allKeptOut([person.id]) : false);
	$effect(() => {
		enrichment.ask(person?.id);
	});
	$effect(() => {
		if (session.isAdmin) loadEnrichBoxes();
	});
	function autoEnrichThis(id: string, box: string = ''): void {
		if (enrichRefused) return void sayKeptLocal();
		void enrichMany('person', [id], box, person?.name);
	}

	const options = $derived<Verb[]>(
		!person
			? []
			: [
					...(session.isAdmin
						? [
								{
									id: 'auto-enrich',
									label: 'Auto-enrich',
									icon: 'auto_fix_high' as const,
									...(enrichRefused
										? { disabled: true, ...(enrichWhy ? { why: enrichWhy } : {}) }
										: {}),
									...(enrichBoxes().length > 0 && !enrichRefused
										? {
												children: autoEnrichRows(enrichBoxes(), (_ids, box) =>
													autoEnrichThis(person.id, box)
												)
											}
										: { run: () => autoEnrichThis(person.id) })
								},
								{
									id: 'enrich',
									label: 'Enrich',
									icon: 'backlight_low' as const,
									...(enrichRefused
										? { disabled: true, ...(enrichWhy ? { why: enrichWhy } : {}) }
										: {}),
									run: () => (enrichRefused ? sayKeptLocal() : (lookUpOpen = true))
								},
								{
									id: 'keep-local',
									label: enrichKept ? 'Allow enrichment' : "Don't enrich",
									icon: enrichKept ? ('public' as const) : ('shield' as const),
									run: () =>
										void setKeptLocal('person', person.id, !enrichKept).then((state) =>
											enrichment.mark([person.id], state)
										)
								},
								{
									id: 'keep-from-swaps',
									label: swapKept ? 'Allow swapping' : "Don't swap",
									icon: swapKept ? ('swap_horiz' as const) : ('do_not_disturb_on' as const),
									run: () =>
										void setKeptFromSwaps('person', person.id, !swapKept).then(
											(state) => swaps.mark(state),
											() => toasts.show("Sift couldn't save the swapping choice", { tone: 'error' })
										)
								},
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
										merging = person.id;
										mergeOpen = true;
									}
								}
							]
						: []),
					...askForThing(session.isAdmin, 'person', person),
					person.vault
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
				]
	);

	$effect(() => {
		if (untrack(() => lookUpOpen)) return;
		if (page.url.searchParams.get('enrich') === '1' && !untrack(() => enrichRefused))
			lookUpOpen = true;
	});

	$effect(() => {
		void personId;
		sources = [];
		madeBy = null;
		untrack(() => void reloadSources());
	});

	async function afterLinked() {
		const one = personId;
		await reloadSources();
		if (!one || !here.about(one)) return;
		try {
			subject.value = await people.one(one);
		} catch {}
	}

	async function reloadSources() {
		if (!personId) return;
		const ask = (sourcesAsked += 1);
		const held = await sourcesOf('person', personId);
		if (ask !== sourcesAsked) return;
		sources = held.links;
		madeBy = held.madeBy;
	}

	const recordValues = $derived({
		...(person?.record ?? {}),
		name: person?.name ?? '',
		aliases: aliases.map((one) => one.alias),
		details: notes,
		links,
		tags,
		sources
	});

	const APART = ['name', 'details', 'aliases', 'links', 'tags', 'accounts', 'sources', 'age'];

	function recordFrom(draft: Record<string, unknown>): Record<string, unknown> {
		const out: Record<string, unknown> = {};
		for (const one of fields.of('person')) {
			if (APART.includes(one.key)) continue;
			out[one.key] = draft[one.key] ?? null;
		}
		return out;
	}

	$effect(() => {
		const id = personId;
		if (!id || notesFor === id) return;
		notesFor = id;
		notesLoaded = false;
		void (async () => {
			try {
				const held = await api.get<components['schemas']['PersonNotes']>(`/people/${id}/notes`);
				if (notesFor !== id) return;
				notes = held.notes ?? '';
			} catch {
				if (notesFor === id) notes = '';
			} finally {
				if (notesFor === id) notesLoaded = true;
			}
		})();
	});

	const RECORD_FORM = 'person-record-form';

	async function removePerson() {
		await deleteFromPage('person', person, (one) => people.remove(one), here);
	}

	const hiddenAs = $derived({
		noun: 'Person',
		plural: 'People',
		stays: vault.unlocked,
		named: (id: string) => (person ? thing('person', id, person.name) : undefined),
		set: (id: string, flag: boolean) => people.setVault(id, flag)
	});

	async function conceal() {
		if (!person) return;
		const one = person.id;
		const moved = await setHidden([one], true, hiddenAs);
		if (moved.length > 0 && here(one)) await leaveFor('/people');
	}

	let pickingPicture = $state(false);

	const coverOf =
		(one: string) => async (assetId: string | null, atMs: number | null, more?: CoverMore) => {
			subject.value = await people.setCover(one, assetId, atMs, more);
		};

	async function makeCover(
		assetId: string,
		atMs: number | null = null,
		frame: Frame | null = null
	) {
		try {
			subject.value = await people.setCover(personId, assetId, atMs, { frame });
			toasts.show('Cover set', { tone: 'success' });
		} catch (error) {
			toasts.show("Sift couldn't use that picture as the cover", { tone: 'error', failure: error });
		}
	}

	async function uploadCover(file: File) {
		subject.value = await people.uploadCover(personId, file);
		toasts.show('Cover set', { tone: 'success' });
	}

	async function reveal() {
		if (!person) return;
		await setHidden([person.id], false, hiddenAs);
	}
	const crumbs = $derived<Crumb[]>([
		{ label: 'People', href: '/people' },
		{ label: person?.name ?? '' }
	]);

	const UNREADABLE = "Sift couldn't load that Person. Try again in a moment.";

	const countsLine = $derived.by(() => {
		if (!person) return '';
		const files =
			person.asset_count === 0
				? 'On no files'
				: `On ${filesSized(person.asset_count, sizeOf(person))}`;
		if (!person.merging) return files;
		return joinCounts(files, stillMerging(person.name, imports.queue?.checking_database));
	});
</script>

<svelte:head><title>Person</title></svelte:head>

{#if person}
	<EntityDropZone kind="person" id={person.id} name={person.name} />
{/if}

{#if subject.settling || !cover.ready}
	<DetailLoading kind="person" icon={iconOf('person')} {crumbs} under={session.isAdmin} />
{:else if subject.unreadable}
	<Problem failure={subject.failure} message={UNREADABLE} />
{:else if !person}
	<Empty scope="page" icon="person" title="Sift couldn't find that Person">
		They may have been deleted, or merged into another person.
	</Empty>
{:else}
	{#snippet identity()}
		<EntityHeader
			bind:editing
			icon={iconOf('person')}
			kind="person"
			saveForm={editing ? RECORD_FORM : undefined}
			deleteWord="person"
			ondelete={session.isAdmin ? removePerson : undefined}
			mayEdit={session.isAdmin}
			name={person.name}
			onpicture={() => (pickingPicture = true)}
			oncover={coverOf(person.id)}
			coverHref={`/people/${person.id}`}
			coverAssetId={person.cover_asset_id}
			coverUploadId={person.cover_upload_id}
			coverAtMs={person.cover_at_ms}
			coverFrame={person.cover_frame}
			coverTrackId={person.cover_track_id}
			creatorName={person.name}
			pmvCreator={person.pmv_creator}
			art={person.art}
			counts={countsLine}
			oCount={person.o_count}
			favorite={person.favorite}
			rating={person.rating}
			enrichedBy={sources.map((one) => ({ name: one.box_name, box: one.box_slug }))}
			{madeBy}
			{tags}
			onfavorite={(next) => heart(next)}
			onrate={(next) => rate(next)}
			onuntag={session.isAdmin ? (tagId) => untag(tagId) : undefined}
			ontag={session.isAdmin ? (tag) => addTag(tag) : undefined}
			{options}
			optionIds={[person.id]}
		>
			{#snippet summary()}
				<RecordSummary subject="person" label="About {person.name}" values={recordValues} />
			{/snippet}

			{#snippet facts()}
				<RecordFacts
					subject="person"
					label="Facts about {person.name}"
					values={recordValues}
					given={givenBy(sources)}
				/>
			{/snippet}

			{#snippet record()}
				<StashBoxIds
					subject="person"
					id={person.id}
					name={person.name}
					links={sources}
					mayForget={session.isAdmin}
					onforgot={reloadSources}
				/>
				<RecordView
					subject="person"
					label="More about {person.name}"
					values={recordValues}
					given={givenBy(sources)}
				/>
			{/snippet}

			{#snippet underCover()}
				{#if session.isAdmin}
					<div class="recognition">
						<WaitingForYou
							personId={person.id}
							name={person.name}
							refresh={agreed}
							help={starterBoxes ? startersSay(starterBoxes) : undefined}
						/>
						<RecognitionStrength
							personId={person.id}
							name={person.name}
							refresh={agreed}
							onstarters={(boxes) => (starterBoxes = boxes)}
						/>
						<HeldFaces
							personId={person.id}
							name={person.name}
							onadded={(added) => {
								if (added > 0) agreed += 1;
							}}
						/>
					</div>
				{/if}
			{/snippet}
		</EntityHeader>
	{/snippet}

	{#snippet noFiles(failure?: unknown)}
		{#if failure}
			<Problem {failure} message={UNREADABLE} />
		{:else}
			<Empty scope="page" icon="person" title="No files yet">
				Select files in Browse and add them to this Person.
				{#snippet action()}
					<Button
						onclick={() => {
							if (here(personId)) void goto('/browse');
						}}
					>
						Open Browse
					</Button>
				{/snippet}
			</Empty>
		{/if}
	{/snippet}

	{#snippet editing_form()}
		<RecordForm
			subject="person"
			formId={RECORD_FORM}
			label="Editing {person.name}"
			values={{ ...recordValues, links: links.map((one) => one.url) }}
			onsave={saveRecord}
			oncancel={() => (editing = false)}
		/>
	{/snippet}

	{#snippet tabStrip()}
		{#if counts.answered}
			<EntityTabs
				tabs={tabsCarryingPicks(tabs, page.url)}
				current={showingHistory ? HISTORY : shown}
				label="What to show for {person.name}"
			/>
		{:else}
			<HeaderSkeleton look="tabs" />
		{/if}
		<PickedFilter />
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
			subject="person"
			id={personId}
			name={person.name}
		>
			{#snippet waiting()}
				{#if session.isAdmin}
					<Disagreements
						subject="person"
						localId={person.id}
						onchange={(found, named) => counts.sawDisagreements(found, named)}
						onwritten={() => void afterLinked()}
					/>
				{/if}
			{/snippet}
		</EntityHistory>
	{:else}
		<TabHold tab={shown} wallOf={wallOfTab}>
			{#snippet surface(tab, arrived)}
				{#if tab === 'files'}
					<AssetGrid
						oncount={arrived}
						query={{ people: person.id }}
						title="Files"
						titleLevel={2}
						beside={tabStrip}
						titleHidden
						above={identity}
						{crumbs}
						empty={emptyWallSays(
							'files',
							fileWords.asked,
							false,
							'No files yet. Select files in Browse and add them to this Person.'
						)}
						nothing={session.isAdmin && person.asset_count === 0 && !fileWords.asked
							? noFiles
							: undefined}
						pinnable
					>
						{#snippet tools()}
							<WallControls
								noun="file"
								plural="files"
								bind:term={fileWords.term}
								onsettled={(typed) => fileWords.write(typed)}
							/>
						{/snippet}
						{#snippet menuExtra(item)}
							{#if session.isAdmin}
								<ContextMenuItem
									label={person?.cover_asset_id === item.id
										? 'This is the cover'
										: 'Choose as the cover'}
									icon="star"
									disabled={person?.cover_asset_id === item.id}
									why={person?.cover_asset_id === item.id ? GREYED.chosenPicture : ''}
									onselect={() => void makeCover(item.id)}
								/>
							{/if}
						{/snippet}
					</AssetGrid>
				{:else}
					<RelatedWall
						on="person"
						id={personId}
						named={person.name}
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
					>
						{#snippet under(row, drawn)}
							{#if drawn === 'sites'}
								<UsernameLines
									usernames={usernamesHere.of(row.id)}
									onchanged={() => void usernamesHere.read({ personId })}
								/>
							{/if}
						{/snippet}
					</RelatedWall>
				{/if}
			{/snippet}
		</TabHold>
	{/if}
{/if}

<ConfirmDialog
	bind:open={confirmVault}
	title={person ? `Hide ${person.name}?` : 'Hide this Person?'}
	consequence={"This hides the Person and their files from every page, count and search in your library. To see them again, unlock Hidden with your PIN. This doesn't affect what other users can see."}
	confirmLabel="Hide"
	onconfirm={conceal}
/>

<ShareDialog bind:open={shareOpen} targets={shareTarget ? [shareTarget] : []} />

{#if person}
	<MergeEntities
		people={[person]}
		withButton={false}
		bind:open={mergeOpen}
		onmerged={(into) => {
			if (here(merging)) void goto(`/people/${into}`);
		}}
	/>
{/if}

{#if person}
	<LinkToStashBox
		bind:open={lookUpOpen}
		subject="person"
		id={person.id}
		name={person.name}
		values={recordValues}
		onlinked={afterLinked}
	/>

	<PickPicture
		bind:open={pickingPicture}
		name={person.name}
		query={{ people: person.id }}
		current={person.cover_asset_id}
		onpick={makeCover}
		onupload={uploadCover}
	/>
{/if}

<style>
	.recognition {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}
</style>
