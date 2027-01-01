<script lang="ts">
	import { withinSentence } from '$lib/shell/within-sentence';
	import { onMount } from 'svelte';
	import { jobChanges, libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import { describeLastChecked } from '$lib/shell/updates.svelte';
	import HeldRoom from '$lib/components/common/HeldRoom.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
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

	const CLEANUP_ROWS = 'maintenance.cleanup';
	$effect(() => {
		if (tidy.loaded) rememberRows(CLEANUP_ROWS, tidy.worthDoing.length);
	});

	const KEEP_DAYS_KEY = 'quarantine.keep_days';
	const panel = new SettingsPanel();
	onMount(() => void panel.load());

	$effect(() =>
		explainAbsentRows((key) => {
			const label = key.startsWith('dedup.') ? panel.entry(key)?.label : undefined;
			if (!label || panel.loading) return null;
			return key === 'dedup.extra_copies'
				? drawnOn(label, { href: '/organize/copies', label: COPY.copiesScreen })
				: drawnOn(label, { href: '/organize/duplicates', label: COPY.duplicatesScreen });
		})
	);

	let tidying = $state<Leftovers | null>(null);
	let tidyOpen = $state(false);

	async function askToTidy(one: Leftovers) {
		const listing = tidy.list(one);
		if (one.count === 1) await listing;
		tidying = one;
		tidyOpen = true;
	}

	async function doTidy() {
		if (tidying) await tidy.run(tidying);
	}

	const tidyConsequence = $derived.by(() => {
		if (!tidying) return '';
		const frees = tidying.frees_bytes ? formatBytes(tidying.frees_bytes) : null;
		const only = tidying.count === 1 ? tidy.listing?.first[0] : undefined;
		const said = only
			? COPY.tidy.consequenceOfOne(tidying.noun, only.name)
			: COPY.tidy.consequence(tidying.count ?? 0, tidying.noun, tidying.nouns, frees);
		return `${said} ${tidying.lost}`;
	});

	const tidyFiles = $derived.by(() => {
		const at = tidy.listing;
		if (!tidying || !at || at.name !== tidying.name || at.first.length === 0) return null;
		const total =
			at.next === null ? at.read : Math.max(at.read + 1, (tidying.count ?? 0) - at.unlisted);
		return { of: at.name, total, more: tidy.moreFiles };
	});

	let problem = $state<string | undefined>(undefined);

	$effect(() => {
		void libraryChanges.generation;
		void tidy.load();
	});

	whenChanged(jobChanges, () => void tidy.load());

	const FOLLOW_EVERY_MS = 2000;
	$effect(() => {
		if (!tidy.following) return;
		const every = setInterval(() => void tidy.follow(), FOLLOW_EVERY_MS);
		return () => clearInterval(every);
	});

	async function doSurvey() {
		await tidy.survey();
	}

	const surveyStanding = $derived.by(() => {
		if (tidy.surveying) return COPY.survey.counting;
		if (tidy.lastSurveyed === null) return COPY.survey.never;
		return COPY.survey.counted(describeLastChecked(tidy.lastSurveyed));
	});

	function standing(one: Leftovers): string {
		if (one.count === null) return COPY.survey.never;
		if (one.count === 0) return COPY.none;
		const said = COPY.howMany(one.count, one.noun, one.nouns);
		const figure = one.frees_bytes ? COPY.toFree(said, formatBytes(one.frees_bytes)) : said;
		return one.stale && one.surveyed_at
			? COPY.survey.old(figure, describeLastChecked(one.surveyed_at))
			: figure;
	}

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

	const rebuildStanding = $derived.by(() => {
		if (tidy.rebuilding !== null) return COPY.rebuild.queued(tidy.rebuilding);
		if (tidy.rebuildable === null)
			return tidy.rebuildCounted ? COPY.cannotCount : COPY.survey.counting;
		return COPY.files(tidy.rebuildable);
	});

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

	<Problem message={problem} />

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

	<SettingGroup id="maintenance.tidy" heading={COPY.cleanup.name} help={COPY.cleanup.help}>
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
				{#each tidy.worthDoing as one (one.name)}
					{@const said = splitHelp(one.detail, 1)}
					{@const run = tidy.runs[one.name]}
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

	<SettingGroup
		id="maintenance.quarantine"
		heading={COPY.quarantine.name}
		help={COPY.quarantine.help}
	>
		{#each panel.pick(KEEP_DAYS_KEY) as entry (entry.key)}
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

	.data {
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}
</style>
