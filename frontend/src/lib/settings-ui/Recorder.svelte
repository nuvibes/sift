<script lang="ts">
	/* `Tasks and Activity > Logs`, under the log: record something slow, then read what held it up. */
	import { faultOr } from '$lib/api/fault';
	import { onMount } from 'svelte';
	import {
		Button,
		FirstFew,
		LabelledRow,
		Note,
		Panel,
		SectionHeading,
		SettingLink,
		ShowMore
	} from '$lib/components/common';
	import BarChart from '$lib/components/charts/BarChart.svelte';
	import ShareBar from '$lib/components/charts/ShareBar.svelte';
	import { NEUTRAL, SHADES, type ChartBar, type Series } from '$lib/components/charts/series';
	import { api } from '$lib/api/client';
	import { triggerDownload } from '$lib/capture/copy-out';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { onRecord } from '$lib/shell/when';
	import { recorder, type Recording } from '$lib/diagnosis/recording.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { COPY, VERDICT_KEY } from './Recorder.search';

	/* At most this many bars in the load chart: a five-minute recording is sampled every second. */
	const MOST_BARS = 60;

	onMount(() => {
		if (session.isAdmin) void recorder.load();
	});

	const running = $derived(recorder.state?.running ?? null);
	const elsewhere = $derived(running !== null && recorder.mine !== running.id);
	const shown = $derived(recorder.shown);
	const kept = $derived(recorder.state?.kept ?? []);

	const requestSteps = new FirstFew(() => shown?.requests.length ?? 0);
	const statementSteps = new FirstFew(() => shown?.statements.length ?? 0);
	const keptSteps = new FirstFew(() => kept.length);

	function took(ms: number | null | undefined): string {
		if (ms === null || ms === undefined) return '';
		return ms < 1000 ? `${Math.round(ms)} ms` : `${(ms / 1000).toFixed(1)} seconds`;
	}

	function percent(share: number): number {
		return Math.round(share * 100);
	}

	const SPLIT: Series[] = [
		{ id: 'network', label: COPY.columns.network, paint: SHADES[0] },
		{ id: 'server', label: COPY.columns.server, paint: SHADES[1] },
		{ id: 'wait', label: COPY.columns.databaseWait, paint: SHADES[2] },
		{ id: 'database', label: COPY.columns.database, paint: NEUTRAL }
	];

	function split(one: Recording['requests'][number]) {
		const database = one.database_ms;
		const wait = one.database_wait_ms;
		const server = Math.max(0, (one.server_ms ?? 0) - database - wait);
		const values = [one.network_ms ?? 0, server, wait, database];
		return SPLIT.map((series, index) => ({ series, value: values[index] }));
	}

	const LOAD: Series[] = [
		{ id: 'sift', label: COPY.sift, paint: SHADES[1] },
		{ id: 'system', label: COPY.system, paint: SHADES[2] },
		{ id: 'others', label: COPY.others, paint: NEUTRAL }
	];

	/* The samples in at most `MOST_BARS` groups, each the average of its seconds. */
	function loadBars(recording: Recording): ChartBar[] {
		const samples = recording.samples.filter((one) => one.processor_sift !== null);
		if (samples.length === 0) return [];
		const per = Math.ceil(samples.length / MOST_BARS);
		const bars: ChartBar[] = [];
		for (let at = 0; at < samples.length; at += per) {
			const group = samples.slice(at, at + per);
			const mean = (pick: (one: (typeof group)[number]) => number | null | undefined) =>
				group.reduce((sum, one) => sum + (pick(one) ?? 0), 0) / group.length;
			bars.push({
				label: `${Math.round(group[0].at_ms / 1000)} s`,
				parts: [
					{ series: 'sift', value: mean((one) => one.processor_sift) },
					{ series: 'system', value: mean((one) => one.processor_system) },
					{ series: 'others', value: mean((one) => one.processor_others) }
				]
			});
		}
		return bars;
	}

	const bars = $derived(shown ? loadBars(shown) : []);

	async function save(id: string) {
		try {
			const file = await api.get<Blob>(`/diagnosis/${id}/export`, { asBlob: true });
			const url = URL.createObjectURL(file);
			triggerDownload(url, COPY.fileName);
			setTimeout(() => URL.revokeObjectURL(url), 0);
			toasts.show(COPY.saved, { tone: 'success' });
		} catch (error) {
			toasts.show(COPY.cannotSave, { tone: 'error', failure: error });
		}
	}
</script>

{#if session.isAdmin}
	<SettingGroup id="activity.recorder" heading={COPY.heading} help={COPY.help}>
		<LabelledRow
			label={running ? COPY.recording : COPY.startLabel}
			help={running ? COPY.endsByItself : COPY.otherDevice}
		>
			{#if running}
				<Button busy={recorder.busy} onclick={() => void recorder.stop()}>
					{COPY.stop}
				</Button>
			{:else}
				<Button busy={recorder.busy} onclick={() => void recorder.start()}>
					{COPY.start}
				</Button>
			{/if}
		</LabelledRow>
		{#if elsewhere}
			<Note>{COPY.elsewhere}</Note>
		{/if}
		{#if recorder.failed}
			<Note tone="caution">{faultOr(recorder.failure, COPY.cannotStart)}</Note>
		{:else if recorder.unread}
			<Note tone="caution">{faultOr(recorder.failure, COPY.cannotLoad)}</Note>
		{/if}
	</SettingGroup>

	{#if shown}
		<SettingGroup id={VERDICT_KEY} heading={COPY.verdict}>
			<div class="verdict">
				{#each shown.findings as finding (finding.name)}
					<Panel inset="md" corner="lg">
						<div class="finding" data-finding={finding.name}>
							<p class="headline">{finding.headline}</p>
							<p class="figure">
								{finding.figure}
								{#if finding.share > 0}<span class="share">
										{COPY.share(percent(finding.share))}
									</span>{/if}
							</p>
							<p>{finding.context}</p>
							{#if finding.at_the_same_time}<p class="same-time">{COPY.sameTime}</p>{/if}
							{#if finding.link}
								<SettingLink
									section={finding.link.section}
									setting={finding.link.setting ?? undefined}
								>
									{COPY.open[finding.link.section] ?? COPY.open.tasks}
								</SettingLink>
							{/if}
						</div>
					</Panel>
				{/each}
				{#if shown.waited_ms > 0}
					<p class="quiet">{COPY.explained(percent(shown.explained_share))}</p>
				{/if}
				{#if shown.not_explained}
					<Note tone="caution">{shown.not_explained} {shown.settle ?? ''}</Note>
				{/if}
				{#each shown.notes as note (note)}
					<Note>{note}</Note>
				{/each}
			</div>

			{#if shown.requests.length > 0}
				<SectionHeading level={3}>{COPY.requests}</SectionHeading>
				<ul class="rows" aria-label={COPY.requests}>
					{#each requestSteps.of(shown.requests) as one, index (index)}
						<li>
							<LabelledRow label={one.route} help={took(one.total_ms)} looseColumn>
								<div class="split">
									<ShareBar parts={split(one)} format={took} label={one.route} />
								</div>
							</LabelledRow>
						</li>
					{/each}
				</ul>
				<ShowMore of={requestSteps} />
			{/if}

			{#if shown.statements.length > 0}
				<SectionHeading level={3}>{COPY.statements}</SectionHeading>
				<ul class="rows" aria-label={COPY.statements}>
					{#each statementSteps.of(shown.statements) as one, index (index)}
						<li>
							<LabelledRow
								label={one.statement}
								help={COPY.runs(one.runs, one.over_budget)}
								looseColumn
							>
								<span class="quiet">{took(one.worst_ms)}</span>
							</LabelledRow>
						</li>
					{/each}
				</ul>
				<ShowMore of={statementSteps} />
			{/if}

			{#if bars.length > 0}
				<SectionHeading level={3}>{COPY.load}</SectionHeading>
				<BarChart
					{bars}
					series={LOAD}
					format={(value) => `${Math.round(value)}%`}
					label={COPY.load}
				/>
				<p class="quiet">{COPY.loadHelp}</p>
			{/if}

			<div class="save">
				<Button tone="secondary" onclick={() => void save(shown.id)}>{COPY.save}</Button>
			</div>
		</SettingGroup>
	{/if}

	{#if kept.length > 0}
		<SettingGroup id="activity.recorder.kept" heading={COPY.kept}>
			<ul class="rows" aria-label={COPY.kept}>
				{#each keptSteps.of(kept) as one (one.id)}
					<li>
						<LabelledRow
							label={onRecord(Date.parse(one.started_at) / 1000)}
							help={one.headline}
							looseColumn
						>
							<Button
								tone="secondary"
								aria-label={COPY.showOne(onRecord(Date.parse(one.started_at) / 1000))}
								onclick={() => void recorder.open(one.id)}
							>
								{COPY.open.verdict}
							</Button>
						</LabelledRow>
					</li>
				{/each}
			</ul>
			<ShowMore of={keptSteps} />
		</SettingGroup>
	{/if}
{/if}

<style>
	.verdict {
		display: grid;
		gap: var(--space-3);
		max-width: var(--reading-measure);
	}

	.finding p {
		margin: 0 0 var(--space-1);
		line-height: 1.5;
	}

	/* The claim leads; its figures are a sentence, so they are set as one. */
	.headline {
		font: var(--text-h2);
	}

	.figure {
		font: var(--text-h3);
	}

	/* One length for every request's bar, whatever its key holds: the bars compare by eye. */
	.split {
		inline-size: calc(var(--page-measure) / 2);
		max-inline-size: 100%;
	}

	.share,
	.same-time {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}

	.share {
		margin-inline-start: var(--space-2);
	}

	.rows {
		margin: 0;
		padding: 0;
		list-style: none;
	}

	.save {
		margin-block-start: var(--space-4);
	}
</style>
