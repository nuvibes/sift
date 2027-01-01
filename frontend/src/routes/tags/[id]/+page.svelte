<script lang="ts">
	import {
		EntityEnrichment,
		autoEnrichRows,
		enrichBoxes,
		loadEnrichBoxes,
		sayKeptLocal,
		setKeptLocal
	} from '$lib/entity/enrichment.svelte';
	import type { CoverMore, Frame } from '$lib/entity/cover-frame';
	import { filesSized, sizeOf } from '$lib/entity/entity-counts';
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import { stillHere } from '$lib/shell/still-here';
	import { deleteFromPage } from '$lib/entity/delete-from-page';
	import { untrack } from 'svelte';
	import { page } from '$app/state';
	import { EntitySubject } from '$lib/entity/subject.svelte';
	import { reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import PickPicture from '$lib/components/entity/PickPicture.svelte';
	import RenameDialog from '$lib/components/entity/RenameDialog.svelte';
	import ShareDialog from '$lib/components/ShareDialog.svelte';
	import type { ShareTarget } from '$lib/library/sharing';
	import { KIND_FACTS, renameRefusal } from '$lib/components/entity/wall-verbs.svelte';
	import HeaderSkeleton from '$lib/components/common/HeaderSkeleton.svelte';
	import DetailLoading from '$lib/components/entity/DetailLoading.svelte';
	import EntityHeader from '$lib/components/entity/EntityHeader.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import { askForThing } from '$lib/swap/ask.svelte';
	import EntityTabs from '$lib/components/entity/EntityTabs.svelte';
	import PickedFilter from '$lib/components/entity/PickedFilter.svelte';
	import { narrowedFilesTotal, picksOf, tabsCarryingPicks } from '$lib/components/entity/picks';
	import EntityHistory from '$lib/components/entity/EntityHistory.svelte';
	import { waitingText } from '$lib/entity/reconcile.svelte';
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
	import { tags, type Tag } from '$lib/entity/tags.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageAbove from '$lib/components/shell/PageAbove.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import RecordForm from '$lib/components/record/RecordForm.svelte';
	import RecordSummary from '$lib/components/record/RecordSummary.svelte';
	import RecordFacts from '$lib/components/entity/RecordFacts.svelte';
	import Disagreements from '$lib/components/record/Disagreements.svelte';
	import RecordView from '$lib/components/record/RecordView.svelte';
	import StashBoxIds from '$lib/components/record/StashBoxIds.svelte';
	import LinkToStashBox from '$lib/components/record/LinkToStashBox.svelte';
	import { givenBy, sourcesOf, type Maker, type StashBoxLink } from '$lib/entity/enrich.svelte';
	import { enrichMany } from '$lib/entity/enrich-many.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import EntityDropZone from '$lib/components/entity/EntityDropZone.svelte';
	import { GREYED } from '$lib/tips/greyed';

	const tagId = $derived(page.params.id ?? '');
	const here = stillHere(() => tagId);
	const HISTORY = 'history';

	const asked = $derived(page.url.searchParams.get('show'));
	const showingHistory = $derived(asked === HISTORY);
	const shown = $derived<RelatedKind>(chosenTab('tag', asked));
	const fileWords = new TabWords();

	const counts = new TabCounts();
	$effect(() => counts.follow('tag', tagId));
	reloadOnLibraryChange(() => counts.refresh());

	const disagreeing = $derived(counts.current.disagreements ?? 0);

	const subject = new EntitySubject<Tag>((id) => tags.one(id));
	subject.follow(() => tagId);
	const tag = $derived(subject.value);

	const RECORD_FORM = 'tag-record-form';

	async function removeTag() {
		await deleteFromPage('tag', tag, (one) => tags.remove(one), here);
	}

	const coverOf =
		(one: string) => async (assetId: string | null, atMs: number | null, more?: CoverMore) => {
			subject.value = await tags.setCover(one, assetId, atMs, more);
		};

	async function makeCover(
		assetId: string,
		atMs: number | null = null,
		frame: Frame | null = null
	) {
		try {
			subject.value = await tags.setCover(tagId, assetId, atMs, { frame });
			toasts.show('Cover set', { tone: 'success' });
		} catch (error) {
			toasts.show("Sift couldn't use that picture as the cover", { tone: 'error', failure: error });
		}
	}

	async function uploadCover(file: File) {
		subject.value = await tags.uploadCover(tagId, file);
		toasts.show('Cover set', { tone: 'success' });
	}

	let narrowedFiles = $state<number | null>(null);
	const filesUnder = $derived(counts.current.files ?? tag?.asset_count);
	const filesUnderBytes = $derived(
		counts.current.files !== undefined ? counts.current.files_bytes : tag ? sizeOf(tag) : null
	);
	let narrowedAsk = 0;
	$effect(() => {
		const url = page.url;
		const subject = tag;
		const ask = (narrowedAsk += 1);
		if (!subject || picksOf(url).length === 0) {
			narrowedFiles = null;
			return;
		}
		void narrowedFilesTotal(url, { tags: tag.id }).then((total) => {
			if (ask === narrowedAsk) narrowedFiles = total;
		});
	});

	const tabs = $derived(
		tagId
			? [
					...tabsFor('tag', tagId, `/tags/${tagId}`, {
						...counts.current,
						files: narrowedFiles ?? filesUnder
					}),
					{
						id: HISTORY,
						label: 'History',
						icon: 'history' as const,
						href: `/tags/${tagId}?show=${HISTORY}`,
						count: counts.current.history,
						attention: disagreeing > 0 ? waitingText(disagreeing, counts.boxes) : undefined
					}
				]
			: []
	);

	let editing = $state(false);

	let renameOpen = $state(false);
	let renameTo = $state('');
	async function renameTag() {
		const to = renameTo.trim();
		if (!tag || !to || to === tag.name) return;
		const { id, asset_count } = tag;
		try {
			subject.value = { ...(await tags.rename(id, to)), asset_count };
			toasts.show('Tag renamed', { tone: 'success' });
		} catch (error) {
			toasts.show(renameRefusal('tag', to, error), { tone: 'error', failure: error });
		}
	}

	const enrichment = new EntityEnrichment('tag');
	enrichment.follow();
	const enrichState = $derived(enrichment.of(tag?.id));
	const enrichRefused = $derived(enrichState?.refused === true);
	const enrichWhy = $derived(enrichState?.why || undefined);
	const enrichKept = $derived(enrichState?.kept_local === true);
	$effect(() => {
		enrichment.ask(tag?.id);
	});
	$effect(() => {
		if (session.isAdmin) loadEnrichBoxes();
	});
	function autoEnrichThis(id: string, box: string = ''): void {
		if (enrichRefused) return void sayKeptLocal();
		void enrichMany('tag', [id], box, tag?.name);
	}

	const options = $derived<Verb[]>(
		session.isAdmin
			? [
					{
						id: 'rename',
						label: 'Rename',
						icon: 'edit_square' as const,
						run: () => {
							renameTo = tag?.name ?? '';
							renameOpen = true;
						}
					},
					{
						id: 'auto-enrich',
						label: 'Auto-enrich',
						icon: 'auto_fix_high' as const,
						...(enrichRefused ? { disabled: true, ...(enrichWhy ? { why: enrichWhy } : {}) } : {}),
						...(tag && enrichBoxes().length > 0 && !enrichRefused
							? {
									children: autoEnrichRows(enrichBoxes(), (_ids, box) => {
										if (tag) autoEnrichThis(tag.id, box);
									})
								}
							: {
									run: () => {
										if (tag) autoEnrichThis(tag.id);
									}
								})
					},
					{
						id: 'enrich',
						label: 'Enrich',
						icon: 'backlight_low' as const,
						...(enrichRefused ? { disabled: true, ...(enrichWhy ? { why: enrichWhy } : {}) } : {}),
						run: () => (enrichRefused ? sayKeptLocal() : (lookUpOpen = true))
					},
					{
						id: 'keep-local',
						label: enrichKept ? 'Allow enrichment' : "Don't enrich",
						icon: enrichKept ? ('public' as const) : ('shield' as const),
						run: () => {
							if (!tag) return;
							const which = tag.id;
							void setKeptLocal('tag', which, !enrichKept).then((state) =>
								enrichment.mark([which], state)
							);
						}
					},
					{
						id: 'share',
						label: 'Edit sharing',
						icon: 'group' as const,
						run: () => (shareOpen = true)
					}
				]
			: askForThing(false, 'tag', tag)
	);
	let shareOpen = $state(false);
	const shareTarget = $derived<ShareTarget | null>(
		tag ? { type: 'tag', id: tag.id, label: tag.name } : null
	);
	let pickingPicture = $state(false);
	let sources = $state<StashBoxLink[]>([]);
	let madeBy = $state<Maker | null>(null);
	let sourcesAsked = 0;
	let lookUpOpen = $state(false);

	$effect(() => {
		if (untrack(() => lookUpOpen)) return;
		if (page.url.searchParams.get('enrich') === '1' && !untrack(() => enrichRefused))
			lookUpOpen = true;
	});

	const recordValues = $derived({
		...(tag?.record ?? {}),
		name: tag?.name ?? '',
		sources
	});

	$effect(() => {
		void tagId;
		sources = [];
		madeBy = null;
		untrack(() => void reloadSources());
	});

	async function afterLinked() {
		const one = tagId;
		await reloadSources();
		if (!one || !here.about(one)) return;
		try {
			subject.value = await tags.one(one);
		} catch {}
	}

	async function reloadSources() {
		if (!tagId) return;
		const ask = (sourcesAsked += 1);
		const held = await sourcesOf('tag', tagId);
		if (ask !== sourcesAsked) return;
		sources = held.links;
		madeBy = held.madeBy;
	}

	async function saveRecord(draft: Record<string, unknown>) {
		if (!tag) return;
		const one = tag.id;
		subject.value = await tags.update(one, {
			name: String(draft.name ?? '').trim() || tag.name,
			description: String(draft.description ?? '').trim(),
			category: String(draft.category ?? '').trim(),
			aliases: ((draft.aliases as string[]) ?? []).map((one) => one.trim()).filter(Boolean),
			parent: String(draft.parent ?? '').trim()
		});
		if (here.about(one)) editing = false;
		toasts.show('Details saved', { tone: 'success' });
	}
	const crumbs = $derived<Crumb[]>([{ label: 'Tags', href: '/tags' }, { label: tag?.name ?? '' }]);
</script>

<svelte:head><title>Tag</title></svelte:head>

{#if tag}
	<EntityDropZone kind="tag" id={tag.id} name={tag.name} />
{/if}

{#if subject.settling}
	<DetailLoading kind="tag" icon={iconOf('tag')} {crumbs} />
{:else if subject.unreadable}
	<Problem
		failure={subject.failure}
		message="Sift couldn't load that Tag. Try again in a moment."
	/>
{:else if !tag}
	<Empty scope="page" icon="shoppingmode" title="Sift couldn't find that Tag">
		It may have been deleted, or merged into another Tag.
	</Empty>
{:else}
	{#snippet tabStrip()}
		{#if counts.answered}
			<EntityTabs
				tabs={tabsCarryingPicks(tabs, page.url)}
				current={showingHistory ? HISTORY : shown}
				label="What to show for {tag.name}"
			/>
		{:else}
			<HeaderSkeleton look="tabs" />
		{/if}
		<PickedFilter />
	{/snippet}

	{#snippet identity()}
		<EntityHeader
			{options}
			optionIds={[tagId]}
			bind:editing
			icon={iconOf('tag')}
			kind="tag"
			mayEdit={session.isAdmin}
			saveForm={editing ? RECORD_FORM : undefined}
			deleteWord="tag"
			ondelete={session.isAdmin ? removeTag : undefined}
			name={tag.name}
			onpicture={() => (pickingPicture = true)}
			oncover={coverOf(tag.id)}
			coverHref={`/tags/${tag.id}`}
			coverAssetId={tag.cover_asset_id}
			coverUploadId={tag.cover_upload_id}
			coverAtMs={tag.cover_at_ms}
			coverFrame={tag.cover_frame}
			art={tag.art}
			counts={`On ${filesSized(filesUnder ?? tag.asset_count, filesUnderBytes)}`}
			oCount={tag.o_count}
			favorite={tag.favorite}
			rating={tag.rating ?? null}
			enrichedBy={sources.map((one) => ({ name: one.box_name, box: one.box_slug }))}
			{madeBy}
			onfavorite={async (next) => {
				const one = tag.id;
				await tags.setFavorite(one, next);
				subject.amend(one, { favorite: next });
			}}
			onrate={async (next) => {
				const one = tag.id;
				await tags.setRating(one, next);
				subject.amend(one, { rating: next });
			}}
		>
			{#snippet summary()}
				<RecordSummary subject="tag" label="About {tag.name}" values={recordValues} />
			{/snippet}

			{#snippet facts()}
				<RecordFacts
					subject="tag"
					label="Facts about {tag.name}"
					values={recordValues}
					given={givenBy(sources)}
				/>
			{/snippet}

			{#snippet record()}
				<StashBoxIds
					subject="tag"
					id={tag.id}
					name={tag.name}
					links={sources}
					mayForget={session.isAdmin}
					onforgot={reloadSources}
				/>
				<RecordView
					subject="tag"
					label="More about {tag.name}"
					values={recordValues}
					given={givenBy(sources)}
				/>
			{/snippet}
		</EntityHeader>
	{/snippet}

	{#snippet editing_form()}
		<RecordForm
			subject="tag"
			formId={RECORD_FORM}
			label="Editing {tag.name}"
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
		<EntityHistory {crumbs} {identity} tabs={tabStrip} subject="tag" id={tagId} name={tag.name}>
			{#snippet waiting()}
				{#if session.isAdmin}
					<Disagreements
						subject="tag"
						localId={tag.id}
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
						query={{ tags: tag.id }}
						title="Files"
						titleLevel={2}
						beside={tabStrip}
						titleHidden
						above={identity}
						{crumbs}
						empty={emptyWallSays('files', fileWords.asked, false, 'Nothing has this Tag yet.')}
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
									label={tag?.cover_asset_id === item.id
										? 'This is the cover'
										: 'Choose as the cover'}
									icon="star"
									disabled={tag?.cover_asset_id === item.id}
									why={tag?.cover_asset_id === item.id ? GREYED.chosenPicture : ''}
									onselect={() => void makeCover(item.id)}
								/>
							{/if}
						{/snippet}
					</AssetGrid>
				{:else}
					<RelatedWall
						on="tag"
						id={tagId}
						named={tag.name}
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
{/if}

{#if tag}
	<LinkToStashBox
		bind:open={lookUpOpen}
		subject="tag"
		id={tag.id}
		name={tag.name}
		values={recordValues}
		onlinked={afterLinked}
	/>
{/if}

{#if tag}
	<PickPicture
		bind:open={pickingPicture}
		name={tag.name}
		query={{ tags: tag.id }}
		current={tag.cover_asset_id}
		onpick={makeCover}
		onupload={uploadCover}
	/>
{/if}

<ShareDialog bind:open={shareOpen} targets={shareTarget ? [shareTarget] : []} />

<RenameDialog
	bind:open={renameOpen}
	named={tag?.name ?? ''}
	consequence="This changes the name for everyone who uses your library."
	bind:value={renameTo}
	maxlength={KIND_FACTS.tag.nameLimit}
	onconfirm={() => void renameTag()}
/>

<style>
</style>
