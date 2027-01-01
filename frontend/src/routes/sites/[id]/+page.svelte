<script lang="ts">
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import type { CoverMore, Frame } from '$lib/entity/cover-frame';
	import {
		filesSaid,
		filesSized,
		joinCounts,
		peopleSaid,
		sizeOf,
		withSize
	} from '$lib/entity/entity-counts';
	import { stillMerging } from '$lib/entity/merge.svelte';
	import { imports } from '$lib/library/imports.svelte';
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { leaveFor } from '$lib/shell/navigation.svelte';
	import { stillHere } from '$lib/shell/still-here';
	import { deleteFromPage } from '$lib/entity/delete-from-page';
	import { page } from '$app/state';
	import Button from '$lib/components/common/Button.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import AssetGrid from '$lib/components/AssetGrid.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageAbove from '$lib/components/shell/PageAbove.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';
	import RecordForm from '$lib/components/record/RecordForm.svelte';
	import HeaderSkeleton from '$lib/components/common/HeaderSkeleton.svelte';
	import DetailLoading from '$lib/components/entity/DetailLoading.svelte';
	import EntityHeader from '$lib/components/entity/EntityHeader.svelte';
	import RecordSummary from '$lib/components/record/RecordSummary.svelte';
	import RecordFacts from '$lib/components/entity/RecordFacts.svelte';
	import Disagreements from '$lib/components/record/Disagreements.svelte';
	import RecordView from '$lib/components/record/RecordView.svelte';
	import StashBoxIds from '$lib/components/record/StashBoxIds.svelte';
	import EntityTabs from '$lib/components/entity/EntityTabs.svelte';
	import PickedFilter from '$lib/components/entity/PickedFilter.svelte';
	import { narrowedFilesTotal, picksOf, tabsCarryingPicks } from '$lib/components/entity/picks';
	import EntityHistory from '$lib/components/entity/EntityHistory.svelte';
	import { waitingText } from '$lib/entity/reconcile.svelte';
	import RelatedWall from '$lib/components/entity/RelatedWall.svelte';
	import TabHold, { wallOfTab } from '$lib/components/entity/TabHold.svelte';
	import MergeEntities from '$lib/components/entity/MergeEntities.svelte';
	import type { Verb } from '$lib/components/common/verbs';
	import { askForThing } from '$lib/swap/ask.svelte';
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
	import { sites, type Site } from '$lib/people/people.svelte';
	import { usernames, type Username } from '$lib/people/usernames.svelte';
	import { bareLine, usernamesHere as fileUsernames } from './usernames-here';
	import UsernameLines from '$lib/components/entity/UsernameLines.svelte';
	import UsernameCard from '$lib/components/entity/UsernameCard.svelte';
	import { libraryChanges, reloadOnLibraryChange } from '$lib/library/changes.svelte';
	import { EntitySubject } from '$lib/entity/subject.svelte';
	import { entityTags } from '$lib/entity/entity-tags.svelte';
	import LinkToStashBox from '$lib/components/record/LinkToStashBox.svelte';
	import PickPicture from '$lib/components/entity/PickPicture.svelte';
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
	import { toasts } from '$lib/shell/toasts.svelte';
	import EntityDropZone from '$lib/components/entity/EntityDropZone.svelte';
	import { GREYED } from '$lib/tips/greyed';

	const siteId = $derived(page.params.id ?? '');
	const here = stillHere(() => siteId);
	const subject = new EntitySubject<Site>((id) => sites.one(id));
	subject.follow(() => siteId);
	const site = $derived(subject.value);

	let editing = $state(false);

	async function saveRecord(draft: Record<string, unknown>) {
		if (!site) return;
		const one = site.id;
		const had = tags;
		const name = String(draft.name ?? '').trim() || site.name;
		const links = ((draft.links as string[]) ?? []).map((one) => one.trim()).filter(Boolean);
		const notes = String(draft.details ?? '').trim() || null;
		const aliases = ((draft.aliases as string[]) ?? []).map((one) => one.trim()).filter(Boolean);
		const parent = String(draft.parent ?? '').trim() || null;
		const saved = await sites.save(one, name, { notes, aliases, parent, links });
		subject.value = { ...saved, o_count: subject.value?.o_count ?? saved.o_count };

		const wantedTags = (draft.tags as { id: string }[] | undefined) ?? [];
		for (const gone of had.filter((tag) => !wantedTags.some((held) => held.id === tag.id))) {
			await entityTags.set('sites', one, gone.id, false);
		}
		for (const added of wantedTags.filter((tag) => !had.some((held) => held.id === tag.id))) {
			await entityTags.set('sites', one, added.id, true);
		}

		if (here.about(one)) editing = false;
		toasts.show('Details saved', { tone: 'success' });
	}

	const HISTORY = 'history';

	const asked = $derived(page.url.searchParams.get('show'));
	const showingHistory = $derived(asked === HISTORY);
	const shown = $derived<RelatedKind>(chosenTab('site', asked));
	const fileWords = new TabWords();

	const counts = new TabCounts();
	$effect(() => counts.follow('site', siteId));
	reloadOnLibraryChange(() => counts.refresh());

	const disagreeing = $derived(counts.current.disagreements ?? 0);

	let narrowedFiles = $state<number | null>(null);
	let narrowedAsk = 0;
	$effect(() => {
		const url = page.url;
		const subject = site;
		const ask = (narrowedAsk += 1);
		if (!subject || picksOf(url).length === 0) {
			narrowedFiles = null;
			return;
		}
		void narrowedFilesTotal(url, { sites: site.id }).then((total) => {
			if (ask === narrowedAsk) narrowedFiles = total;
		});
	});

	const tabs = $derived([
		...tabsFor('site', siteId, `/sites/${siteId}`, {
			...counts.current,
			files: narrowedFiles ?? site?.asset_count
		}),
		{
			id: HISTORY,
			label: 'History',
			icon: 'history' as const,
			href: `/sites/${siteId}?show=${HISTORY}`,
			count: counts.current.history,
			attention: disagreeing > 0 ? waitingText(disagreeing, counts.boxes) : undefined
		}
	]);
	let usernamesAll = $state<readonly Username[]>([]);
	let usernamesAsked = 0;
	const filed = $derived(fileUsernames(usernamesAll));
	const usernamesHere = $derived(filed.held);
	const bareHere = $derived(filed.bare);
	const looseHere = $derived(shown === 'people' ? filed.loose : []);

	async function readUsernames(where: string): Promise<void> {
		const wanted = ++usernamesAsked;
		try {
			const all = await usernames.allOf({ siteId: where });
			if (wanted === usernamesAsked) usernamesAll = all;
		} catch {
			if (wanted === usernamesAsked) usernamesAll = [];
		}
	}

	$effect(() => {
		void libraryChanges.generation;
		const where = siteId;
		if (shown !== 'people' || !where) return;
		untrack(() => void readUsernames(where));
	});

	let busy = $state(false);
	let shareOpen = $state(false);
	const shareTarget = $derived<ShareTarget | null>(
		site ? { type: 'site', id: site.id, label: site.name } : null
	);

	const tags = $derived(entityTags.items);

	let sources = $state<StashBoxLink[]>([]);
	let madeBy = $state<Maker | null>(null);
	let sourcesAsked = 0;
	let lookUpOpen = $state(false);
	let mergeOpen = $state(false);
	let merging = '';

	const enrichment = new EntityEnrichment('site');
	enrichment.follow();
	const enrichState = $derived(enrichment.of(site?.id));
	const enrichRefused = $derived(enrichState?.refused === true);
	const enrichWhy = $derived(enrichState?.why || undefined);
	const enrichKept = $derived(enrichState?.kept_local === true);
	const swaps = new SwapStanding('site');
	const swapKept = $derived(site ? swaps.allKeptOut([site.id]) : false);
	$effect(() => {
		enrichment.ask(site?.id);
	});
	$effect(() => {
		if (session.isAdmin) loadEnrichBoxes();
	});
	function autoEnrichThis(id: string, box: string = ''): void {
		if (enrichRefused) return void sayKeptLocal();
		void enrichMany('site', [id], box, site?.name);
	}

	const options = $derived<Verb[]>(
		!session.isAdmin || !site
			? askForThing(session.isAdmin, 'site', site)
			: [
					{
						id: 'auto-enrich',
						label: 'Auto-enrich',
						icon: 'auto_fix_high' as const,
						...(enrichRefused ? { disabled: true, ...(enrichWhy ? { why: enrichWhy } : {}) } : {}),
						...(enrichBoxes().length > 0 && !enrichRefused
							? {
									children: autoEnrichRows(enrichBoxes(), (_ids, box) =>
										autoEnrichThis(site.id, box)
									)
								}
							: { run: () => autoEnrichThis(site.id) })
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
						run: () =>
							void setKeptLocal('site', site.id, !enrichKept).then((state) =>
								enrichment.mark([site.id], state)
							)
					},
					{
						id: 'keep-from-swaps',
						label: swapKept ? 'Allow swapping' : "Don't swap",
						icon: swapKept ? ('swap_horiz' as const) : ('do_not_disturb_on' as const),
						run: () =>
							void setKeptFromSwaps('site', site.id, !swapKept).then(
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
							merging = site.id;
							mergeOpen = true;
						}
					}
				]
	);

	$effect(() => {
		if (untrack(() => lookUpOpen)) return;
		if (page.url.searchParams.get('enrich') === '1' && !untrack(() => enrichRefused))
			lookUpOpen = true;
	});

	const recordValues = $derived({
		...(site?.record ?? {}),
		name: site?.name ?? '',
		links: ((site?.record?.links as string[] | undefined) ?? []).map((url) => ({ url })),
		details: site?.notes ?? '',
		tags,
		sources
	});

	$effect(() => {
		void siteId;
		sources = [];
		madeBy = null;
		untrack(() => void reloadSources());
	});

	async function afterLinked() {
		const one = siteId;
		await reloadSources();
		if (!one || !here.about(one)) return;
		try {
			subject.value = await sites.one(one);
		} catch {}
	}

	async function reloadSources() {
		if (!siteId) return;
		const ask = (sourcesAsked += 1);
		const held = await sourcesOf('site', siteId);
		if (ask !== sourcesAsked) return;
		sources = held.links;
		madeBy = held.madeBy;
	}

	$effect(() => {
		const id = siteId;
		entityTags.forget();
		if (id) void entityTags.load('sites', id);
	});

	let pickingPicture = $state(false);

	const coverOf =
		(one: string) => async (assetId: string | null, atMs: number | null, more?: CoverMore) => {
			subject.value = await sites.setCover(one, assetId, atMs, more);
		};

	async function makeCover(
		assetId: string,
		atMs: number | null = null,
		frame: Frame | null = null
	) {
		try {
			subject.value = await sites.setCover(siteId, assetId, atMs, { frame });
			toasts.show('Cover set', { tone: 'success' });
		} catch (error) {
			toasts.show("Sift couldn't use that picture as the cover", { tone: 'error', failure: error });
		}
	}

	async function uploadCover(file: File) {
		subject.value = await sites.uploadCover(siteId, file);
		toasts.show('Cover set', { tone: 'success' });
	}

	const RECORD_FORM = 'site-record-form';

	async function removeSite() {
		await deleteFromPage('site', site, (one) => sites.remove(one), here);
	}

	async function heart(favorite: boolean) {
		try {
			const one = siteId;
			await sites.setFavorite(one, favorite);
			subject.amend(one, { favorite });
		} catch (error) {
			toasts.show("Sift couldn't save your favorite", { tone: 'error', failure: error });
		}
	}

	async function rate(rating: number | null) {
		try {
			const one = siteId;
			await sites.setRating(one, rating);
			subject.amend(one, { rating });
		} catch (error) {
			toasts.show("Sift couldn't save your rating", { tone: 'error', failure: error });
		}
	}

	async function addTag(tag: { id: string }) {
		try {
			await entityTags.set('sites', siteId, tag.id, true);
		} catch (error) {
			toasts.show("Sift couldn't add that Tag", { tone: 'error', failure: error });
		}
	}

	async function untag(tagId: string) {
		try {
			await entityTags.set('sites', siteId, tagId, false);
		} catch (error) {
			toasts.show("Sift couldn't remove that Tag", { tone: 'error', failure: error });
		}
	}

	function countsFor(): string {
		if (!site) return '';
		const files = filesSized(site.asset_count, sizeOf(site));
		const counts = joinCounts(files, peopleSaid(site.people_count));
		if (!site.merging) return counts;
		return joinCounts(counts, stillMerging(site.name, imports.queue?.checking_database));
	}

	const crumbs = $derived<Crumb[]>([
		{ label: 'Sites', href: '/sites' },
		{ label: site?.name ?? '' }
	]);
</script>

<svelte:head><title>Site</title></svelte:head>

{#if site}
	<EntityDropZone kind="site" id={site.id} name={site.name} />
{/if}

{#if subject.settling}
	<DetailLoading kind="site" icon={iconOf('site')} {crumbs} />
{:else if subject.unreadable}
	<Problem
		failure={subject.failure}
		message="Sift couldn't load that Site. Try again in a moment."
	/>
{:else if !site}
	<Empty scope="page" icon="public" title="Sift couldn't find that Site">
		It may have been deleted, or merged into another Site.
	</Empty>
{:else}
	{#snippet identity()}
		<EntityHeader
			{options}
			optionIds={[siteId]}
			bind:editing
			icon={iconOf('site')}
			kind="site"
			mayEdit={session.isAdmin}
			saveForm={editing ? RECORD_FORM : undefined}
			deleteWord="Site"
			ondelete={session.isAdmin ? removeSite : undefined}
			name={site.name}
			sitesWithin={site.counts?.sites_within ?? 0}
			siteName={site.name}
			siteIcon={site.icon}
			onpicture={() => (pickingPicture = true)}
			oncover={coverOf(site.id)}
			coverHref={`/sites/${site.id}`}
			coverAssetId={site.cover_asset_id}
			coverUploadId={site.cover_upload_id}
			coverAtMs={site.cover_at_ms}
			coverFrame={site.cover_frame}
			art={site.art}
			counts={countsFor()}
			oCount={site.o_count}
			favorite={site.favorite}
			rating={site.rating ?? null}
			enrichedBy={sources.map((one) => ({ name: one.box_name, box: one.box_slug }))}
			{madeBy}
			{tags}
			onfavorite={(next) => heart(next)}
			onrate={(next) => rate(next)}
			onuntag={session.isAdmin ? (tagId) => untag(tagId) : undefined}
			ontag={session.isAdmin ? (tag) => addTag(tag) : undefined}
		>
			{#snippet summary()}
				<RecordSummary subject="site" label="About {site.name}" values={recordValues} />
			{/snippet}

			{#snippet facts()}
				<RecordFacts
					subject="site"
					label="Facts about {site.name}"
					values={recordValues}
					given={givenBy(sources)}
				/>
			{/snippet}

			{#snippet record()}
				<StashBoxIds
					subject="site"
					id={site.id}
					name={site.name}
					links={sources}
					mayForget={session.isAdmin}
					onforgot={reloadSources}
				/>
				<RecordView
					subject="site"
					label="More about {site.name}"
					values={recordValues}
					given={givenBy(sources)}
				/>
			{/snippet}
		</EntityHeader>
	{/snippet}

	{#snippet tabStrip()}
		{#if counts.answered}
			<EntityTabs
				tabs={tabsCarryingPicks(tabs, page.url)}
				current={showingHistory ? HISTORY : shown}
				label="What to show for {site.name}"
			/>
		{:else}
			<HeaderSkeleton look="tabs" />
		{/if}
		<PickedFilter />
	{/snippet}

	{#snippet editing_form()}
		<RecordForm
			subject="site"
			formId={RECORD_FORM}
			label="Editing {site.name}"
			values={{
				...recordValues,
				links: (site.record?.links as string[] | undefined) ?? []
			}}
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
		<EntityHistory {crumbs} {identity} tabs={tabStrip} subject="site" id={siteId} name={site.name}>
			{#snippet waiting()}
				{#if session.isAdmin}
					<Disagreements
						subject="site"
						localId={site.id}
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
						query={{ sites: site.id }}
						title="Files"
						titleLevel={2}
						beside={tabStrip}
						titleHidden
						above={identity}
						{crumbs}
						empty={emptyWallSays('files', fileWords.asked, false, 'No files from this Site yet.')}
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
									label={site?.cover_asset_id === item.id
										? 'This is the cover'
										: 'Choose as the cover'}
									icon="star"
									disabled={site?.cover_asset_id === item.id}
									why={site?.cover_asset_id === item.id ? GREYED.chosenPicture : ''}
									onselect={() => void makeCover(item.id)}
								/>
							{/if}
						{/snippet}
					</AssetGrid>
				{:else}
					<RelatedWall
						on="site"
						id={siteId}
						named={site.name}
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
						trailing={looseHere.length}
					>
						{#snippet after()}
							{#each looseHere as one (one.id)}
								<UsernameCard
									{one}
									detail={withSize(
										`${filesSaid(one.asset_count)} from this Site`,
										one.asset_count,
										sizeOf(one)
									)}
									onjoined={() => libraryChanges.changed()}
								/>
							{/each}
						{/snippet}
						{#snippet under(row, drawn)}
							{#if drawn === 'people'}
								<UsernameLines
									usernames={usernamesHere.get(row.id) ?? []}
									onchanged={() => void readUsernames(siteId)}
								/>
								{#if !usernamesHere.has(row.id)}
									{#each bareHere.get(row.id) ?? [] as one (one.id)}
										<p class="bare">{bareLine(one)}</p>
									{/each}
								{/if}
							{/if}
						{/snippet}
					</RelatedWall>
				{/if}
			{/snippet}
		</TabHold>
	{/if}
{/if}

<ShareDialog bind:open={shareOpen} targets={shareTarget ? [shareTarget] : []} />

{#if site}
	<MergeEntities
		people={[{ id: site.id, name: site.name }]}
		kind="site"
		withButton={false}
		bind:open={mergeOpen}
		onmerged={(into) => {
			if (here(merging)) void goto(`/sites/${into}`);
		}}
	/>
{/if}

{#if site}
	<LinkToStashBox
		bind:open={lookUpOpen}
		subject="site"
		id={site.id}
		name={site.name}
		values={recordValues}
		onlinked={afterLinked}
	/>

	<PickPicture
		bind:open={pickingPicture}
		name={site.name}
		query={{ sites: site.id }}
		current={site.cover_asset_id}
		onpick={makeCover}
		onupload={uploadCover}
	/>
{/if}

<style>
	.bare {
		margin: 0;
		font: var(--text-label);
		color: var(--sift-ink-3);
	}
</style>
