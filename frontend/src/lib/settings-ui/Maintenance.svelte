<script lang="ts">
	/* Maintenance: the dials, the one-off jobs, and the ways in to the piles they govern. */
	import { withinSentence } from '$lib/shell/within-sentence';
	import { onMount } from 'svelte';
	import { jobChanges, libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import { describeLastChecked } from '$lib/shell/updates.svelte';
	import {
		HeldRoom,
		ConfirmDialog,
		Empty,
		HistorySentence,
		Problem,
		ProgressBar,
		Loading,
		RowSkeleton
	} from '$lib/components/common';
	import { pieceOf } from '$lib/components/common/toast-pieces';
	import { splitHelp } from './help-split';
	import { formatBytes } from './maintenance-state.svelte';
	import { Tidy, type Leftovers } from './tidy.svelte';
	import { rememberRows, rememberedRows } from '$lib/shell/remembered.svelte';
	import { isFinished } from '$lib/jobs/queue.svelte';
	import ActionRow from './ActionRow.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import PaneLede from './PaneLede.svelte';
	import { SettingsPanel } from './panel.svelte';
	import { COPY } from './Maintenance.search';
	import { drawnOn, explainAbsentRows } from '$lib/settings-ui/settings-anchor.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';

	const tidy = new Tidy();

	/* How many rows the Cleanup list had, kept for the room its placeholder takes next time. */
	const CLEANUP_ROWS = 'maintenance.cleanup';
	$effect(() => {
		if (tidy.loaded) rememberRows(CLEANUP_ROWS, tidy.worthDoing.length);
	});

	/* How long quarantined files are kept: the one registered setting on this pane. */
	const KEEP_DAYS_KEY = 'quarantine.keep_days';
	const panel = new SettingsPanel();
	onMount(() => void panel.load());

	/* How alike two files must be and which copy stays are Organize's Near duplicates controls,
	   drawn beside the groups they decide; removing extra copies is on Exact duplicates. */
	$effect(() =>
		explainAbsentRows((key) => {
			const label = key.startsWith('dedup.') ? panel.entry(key)?.label : undefined;
			if (!label || panel.loading) return null;
			return key === 'dedup.extra_copies'
				? drawnOn(label, { href: '/organize/copies', label: COPY.copiesScreen })
				: drawnOn(label, { href: '/organize/duplicates', label: COPY.duplicatesScreen });
		})
	);

	/* The log: what it records and how much disk it may use. */
	let tidying = $state<Leftovers | null>(null);
	let tidyOpen = $state(false);

	async function askToTidy(one: Leftovers) {
		const listing = tidy.list(one);
		// One file is asked about by its name, so its name is read first.
		if (one.count === 1) await listing;
		tidying = one;
		tidyOpen = true;
	}

	async function doTidy() {
		if (tidying) await tidy.run(tidying);
	}

	/* The two sentences in front of an irreversible button: what is deleted, and what goes with it.
	   Which folders, and what these are, are folded under More about this. */
	const tidyConsequence = $derived.by(() => {
		if (!tidying) return '';
		const frees = tidying.frees_bytes ? formatBytes(tidying.frees_bytes) : null;
		const only = tidying.count === 1 ? tidy.listing?.first[0] : undefined;
		const said = only
			? COPY.tidy.consequenceOfOne(tidying.noun, only.name)
			: COPY.tidy.consequence(tidying.count ?? 0, tidying.noun, tidying.nouns, frees);
		return `${said} ${tidying.lost}`;
	});

	/* The files under the count: how many can be named, less what is in Hidden. */
	const tidyFiles = $derived.by(() => {
		const at = tidy.listing;
		if (!tidying || !at || at.name !== tidying.name || at.first.length === 0) return null;
		const total =
			at.next === null ? at.read : Math.max(at.read + 1, (tidying.count ?? 0) - at.unlisted);
		return { of: at.name, total, more: tidy.moreFiles };
	});

	let problem = $state<string | undefined>(undefined);

	/* Loaded on arrival, and again whenever the library's shape changes underneath. */
	$effect(() => {
		void libraryChanges.generation;
		/* No duplicate read here: loading BOTH duplicate lists for two counts beside two buttons
		   means, on a large library, clustering every pending pair every time somebody opens
		   Maintenance to change something else entirely. */
		void tidy.load();
	});

	/* And the tidy list again whenever the queue moves: the counts that read the disk are taken
	   by a job, and the moment it finishes is the moment the numbers change. */
	whenChanged(jobChanges, () => void tidy.load());

	/* While a Cleanup task runs, its bar is asked about every few seconds, whatever rings. */
	const FOLLOW_EVERY_MS = 2000;
	$effect(() => {
		if (!tidy.following) return;
		const every = setInterval(() => void tidy.follow(), FOLLOW_EVERY_MS);
		return () => clearInterval(every);
	});

	async function doSurvey() {
		await tidy.survey();
	}

	/* Under the survey row's help: when the counts that read the disk were last taken, or that
	   they are being taken, or that they never have been. */
	const surveyStanding = $derived.by(() => {
		if (tidy.surveying) return COPY.survey.counting;
		if (tidy.lastSurveyed === null) return COPY.survey.never;
		return COPY.survey.counted(describeLastChecked(tidy.lastSurveyed));
	});

	/* What a row's figure says. A count that has never been taken says so, rather than reading
	   as nothing to remove. */
	function standing(one: Leftovers): string {
		if (one.count === null) return COPY.survey.never;
		if (one.count === 0) return COPY.none;
		const said = COPY.howMany(one.count, one.noun, one.nouns);
		const figure = one.frees_bytes ? COPY.toFree(said, formatBytes(one.frees_bytes)) : said;
		// The confirm quotes this count, so an old one is counted again before it is deleted from.
		return one.stale && one.surveyed_at
			? COPY.survey.old(figure, describeLastChecked(one.surveyed_at))
			: figure;
	}

	/* Why a row's Delete is greyed. */
	function whyNoDelete(one: Leftovers): string {
		if (one.running) return GREYED.deleteRunning;
		if (one.count === 0) return GREYED.nothingToDelete;
		return one.count === null || one.stale ? GREYED.countFirst : '';
	}

	let rebuildOpen = $state(false);
	let restyleOpen = $state(false);

	async function doOptimize() {
		problem = await tidy.optimize();
	}

	async function doRebuild() {
		problem = await tidy.rebuildThumbnails();
	}

	async function doRestyle() {
		problem = await tidy.rebuildPreviews();
	}

	/* Beside the button: how many files it is about, or what the last press did. */
	const rebuildStanding = $derived.by(() => {
		if (tidy.rebuilding !== null) return COPY.rebuild.queued(tidy.rebuilding);
		if (tidy.rebuildable === null)
			return tidy.rebuildCounted ? COPY.cannotCount : COPY.survey.counting;
		return COPY.files(tidy.rebuildable);
	});

	/* Beside the preview button. */
	const restyleStanding = $derived.by(() => {
		if (tidy.restyling) return COPY.restyle.generating;
		if (tidy.restyleable === null)
			return tidy.restyleCounted ? COPY.cannotCount : COPY.survey.counting;
		if (tidy.restyleable === 0) return COPY.restyle.upToDate;
		return COPY.files(tidy.restyleable);
	});
</script>

<section>
	<PaneLede text={COPY.lede} />

	<!-- One line, and assertive: these are failures, and `status` is the polite register that a
	     screen reader may hold until it is finished with whatever else it was saying. -->
	<Problem message={problem} />

	<!-- ------------------------------------------------------------------ upkeep -->
	<!-- Three acts that remove no data, as the page's first group under a heading of its own, so
	     the pane reads as three groups and only Cleanup deletes. Each is minutes of the machine on
	     a large library, so each says how much it is about before it is pressed. -->
	<SettingGroup heading={COPY.upkeep.name}>
		<ActionRow
			label={COPY.optimize.name}
			help={COPY.optimize.help}
			disclosure={COPY.optimize.more}
			note={tidy.optimized
				? tidy.optimized.freed > 0
					? COPY.optimize.freed(formatBytes(tidy.optimized.freed), formatBytes(tidy.optimized.now))
					: COPY.optimize.nothingFreed(formatBytes(tidy.optimized.now))
				: undefined}
			action={COPY.optimize.action}
			disabled={momentary(tidy.busy)}
			onclick={doOptimize}
		/>

		<ActionRow
			id="maintenance.rebuild"
			label={COPY.rebuild.name}
			help={COPY.rebuild.help}
			disclosure={COPY.rebuild.more}
			note={rebuildStanding}
			action={COPY.rebuild.action}
			disabled={tidy.busy || tidy.rebuildable === null || tidy.rebuildable === 0}
			why={tidy.rebuildable === 0 ? GREYED.nothingToGenerate : ''}
			onclick={() => (rebuildOpen = true)}
		/>

		<ActionRow
			label={COPY.restyle.name}
			help={COPY.restyle.help}
			disclosure={COPY.restyle.more}
			note={restyleStanding}
			action={COPY.restyle.action}
			disabled={tidy.busy || !tidy.restyleable}
			why={tidy.restyleable === 0 ? GREYED.nothingToGenerate : ''}
			onclick={() => (restyleOpen = true)}
		/>
	</SettingGroup>

	<!-- ------------------------------------------------------------------ tidy up -->
	<!-- One group: the count row first, then the list of tidyings the counts are about, with the
	     line between rows. -->
	<SettingGroup id="maintenance.tidy" heading={COPY.cleanup.name} help={COPY.cleanup.help}>
		<!-- The counts that read the disk are taken on request, as a job, and kept: reading every
		     picture Sift has made takes seconds on a fast disk and much longer on a share. -->
		<ActionRow
			id="maintenance.survey"
			label={COPY.survey.name}
			help={COPY.survey.help}
			action={COPY.survey.action}
			icon="search"
			disabled={tidy.surveying}
			why={tidy.surveying ? GREYED.countRunning : ''}
			onclick={doSurvey}
		>
			{surveyStanding}
		</ActionRow>

		<Problem message={tidy.problem} />

		<HeldRoom what="maintenance.cleanup" waiting={tidy.loading && !tidy.loaded}>
			{#if tidy.loading && !tidy.loaded}
				<Loading scope="part">
					<RowSkeleton look="setting" foot rows={Math.max(1, rememberedRows(CLEANUP_ROWS, 4))} />
				</Loading>
			{:else if !tidy.loaded}
				<Problem failure={tidy.failure} message={COPY.cannotCheck} />
			{:else}
				{#if !tidy.anythingToDo}
					<Empty scope="block">
						{COPY.nothing}
						{#if tidy.lastRun}
							{COPY.deleted(tidy.lastRun.removed, tidy.lastRun.noun, tidy.lastRun.nouns)}
						{/if}
					</Empty>
				{:else if tidy.lastRun}
					<p class="total">
						<strong class="data">{tidy.lastRun.removed}</strong>
						{COPY.deletedFrom(tidy.lastRun.removed, tidy.lastRun.noun, tidy.lastRun.nouns)}
						{withinSentence(tidy.lastRun.title)}.
					</p>
				{/if}
				<!-- Every kind is listed, including the ones with nothing to remove. -->
				{#each tidy.worthDoing as one (one.name)}
					<!-- The count is the row's value and Delete its verb, disabled at none: the row says
				     what the control is FOR even when there is nothing for it to do. The server's
				     description is one sentence of help and the rest under More about this. -->
					{@const said = splitHelp(one.detail, 1)}
					{@const run = tidy.runs[one.name]}
					<!-- The count stays beside Delete; what the last run did and which folders the
				     count is in are read when wanted, so they are folded with the rest. -->
					{@const lastNote = run && isFinished(run.state) ? run.note : null}
					{#snippet more()}
						{#if said.more}<p>{said.more}</p>{/if}
						{#if one.lost}<p>{one.lost}</p>{/if}
						{#if lastNote}<p>{lastNote}</p>{/if}
						{#if one.places?.length}
							<p><HistorySentence pieces={COPY.tidy.places(one.places).map(pieceOf)} /></p>
						{/if}
					{/snippet}
					<ActionRow
						label={one.title}
						help={said.help}
						disclosure={said.more || one.lost || lastNote || one.places?.length ? more : undefined}
						note={standing(one)}
						action={COPY.delete}
						actionLabel={COPY.deleteWhat(one.title)}
						destructive
						disabled={tidy.busy || one.running || !one.count || one.stale}
						why={whyNoDelete(one)}
						onclick={() => void askToTidy(one)}
					>
						{#if run && !isFinished(run.state)}
							<!-- The task's own count over its total, and Time left once there is a pace. -->
							<ProgressBar
								value={run.state === 'running' ? run.fraction * 100 : null}
								label={one.title}
							/>
							<p>
								{[run.note ?? COPY.tidy.working, run.timeLeft && `${run.timeLeft}.`]
									.filter(Boolean)
									.join(' ')}
							</p>
						{:else if one.running}
							<p>{COPY.tidy.working}</p>
						{/if}
					</ActionRow>
				{/each}
			{/if}
		</HeldRoom>
	</SettingGroup>

	<!-- ------------------------------------------------------------------- quarantine -->
	<!-- How long they are kept. The sweep runs by itself once a day in quiet hours and shows in
	     Activity; nobody decides when, so no When is drawn for it. -->
	<SettingGroup
		id="maintenance.quarantine"
		heading={COPY.quarantine.name}
		help={COPY.quarantine.help}
	>
		{#each panel.pick(KEEP_DAYS_KEY) as entry (entry.key)}
			<!-- What the sweep does closes the row's own fold: a second one stood right over it. -->
			<SettingRow
				entry={{
					...entry,
					disclosure: [entry.disclosure, COPY.quarantine.more].filter(Boolean).join(' ')
				}}
				value={panel.value(entry.key)}
				onchange={(next: unknown) => panel.save(entry.key, next)}
			/>
		{/each}
	</SettingGroup>
</section>

<ConfirmDialog
	bind:open={rebuildOpen}
	title={COPY.rebuild.title}
	consequence={COPY.rebuild.consequence(tidy.rebuildable ?? 0)}
	more={COPY.rebuild.consequenceMore}
	confirmLabel={COPY.rebuild.action}
	onconfirm={doRebuild}
/>

<ConfirmDialog
	bind:open={restyleOpen}
	title={COPY.restyle.title}
	consequence={COPY.restyle.consequence(tidy.restyleable ?? 0)}
	more={COPY.restyle.consequenceMore}
	confirmLabel={COPY.restyle.action}
	onconfirm={doRestyle}
/>

<ConfirmDialog
	bind:open={tidyOpen}
	title={tidying ? COPY.tidy.title(withinSentence(tidying.title)) : ''}
	consequence={tidyConsequence}
	more={tidying?.detail ?? ''}
	extra={tidyOpens}
	confirmLabel={COPY.tidy.confirm}
	destructive
	onconfirm={doTidy}
/>

<!-- What the count is made of, read before it goes: the library folders, and the files by name. -->
{#snippet tidyOpens()}
	{#if tidying?.places?.length}
		<p class="opens"><HistorySentence pieces={COPY.tidy.places(tidying.places).map(pieceOf)} /></p>
	{/if}
	{#if tidyFiles && tidy.listing}
		<div class="opens">
			<HistorySentence
				pieces={[]}
				detail={[{ kind: 'asset', words: COPY.tidy.files, entries: tidy.listing.first }]}
				files={tidyFiles}
			/>
		</div>
	{/if}
	{#if tidy.listing?.unlisted}<p class="opens">{COPY.tidy.inHidden(tidy.listing.unlisted)}</p>{/if}
	{#if tidying && tidy.listing?.needsUnlock}
		<p class="opens">{COPY.tidy.unlockToList(tidying.count ?? 0)}</p>
	{/if}
	{#if tidy.listing?.failed}<Problem
			failure={tidy.listing.failure}
			message={COPY.tidy.cannotList}
		/>{/if}
{/snippet}

<!-- The log is Activity's Log tab. See `Logs.svelte`. -->

<style>
	.total {
		margin: 0 0 var(--space-4);
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	.opens {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	/* Machine facts line up in a column, so a stack of sizes can be read down rather than across. */
	.data {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}
</style>
