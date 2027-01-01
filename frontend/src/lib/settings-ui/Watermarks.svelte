<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import { runsOn } from './runs-on.svelte';
	import { onMount } from 'svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import {
		fetchSettings,
		refusalOf,
		saveSettings,
		type SettingEntry
	} from '$lib/settings-ui/settings';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import {
		WATERMARKS_ENABLED_KEY as ENABLED_KEY,
		WATERMARKS_DEVICE_KEY as DEVICE_KEY,
		fetchWatermarkModels,
		forgetWatermarkReads,
		watermarkStatus,
		type WatermarkStatus
	} from '$lib/library/watermarks.svelte';
	import { modelFetch } from '$lib/jobs/watermarks-runs.svelte';
	import DeviceRow from './DeviceRow.svelte';
	import FeatureSwitch, { namesOf } from './FeatureSwitch.svelte';
	import { explainAbsentRows, NOTHING_TO_DELETE } from '$lib/settings-ui/settings-anchor.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import PaneLede from './PaneLede.svelte';
	import ActionRow from './ActionRow.svelte';
	import RecognitionPane, {
		DANGER_HEADING,
		runningOn,
		openPage,
		type SubPage
	} from './RecognitionPane.svelte';
	import { filedUnder } from './drilldown.svelte';
	import { COPY, SEARCHABLE, WATERMARK_RESULTS, watermarksStatusLine } from './Watermarks.search';

	const FIELDS = [DEVICE_KEY];

	let entries = $state<Map<string, SettingEntry>>(new Map());
	let enabled = $state(false);
	let status = $state<WatermarkStatus | null>(null);
	let loadFailed = $state(false);
	let failure: unknown = $state(null);
	let forgetting = $state(false);

	let generation = 0;

	const consentEntry = $derived(entries.get(ENABLED_KEY));

	onMount(() => {
		void load();
		void modelFetch.resume();
	});

	whenChanged(settingChanges, () => void load());

	async function load() {
		const mine = generation;
		try {
			const sections = await fetchSettings();
			const all = sections.flatMap((section) => section.settings ?? []);
			const state = await watermarkStatus().catch(() => null);
			if (mine !== generation) return;
			entries = new Map(all.map((entry) => [entry.key, entry]));
			enabled = Boolean(entries.get(ENABLED_KEY)?.value);
			status = state;
			loadFailed = false;
		} catch (error) {
			if (mine === generation) [loadFailed, failure] = [true, error];
		}
	}

	async function save(key: string, value: unknown) {
		generation += 1;
		const entry = entries.get(key);
		const previous = entry?.value;
		if (entry) entries.set(key, { ...entry, value });
		entries = new Map(entries);
		try {
			await saveSettings({ [key]: value });
			status = await watermarkStatus().catch(() => status);
		} catch (error) {
			if (entry) entries.set(key, { ...entry, value: previous });
			entries = new Map(entries);
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		}
	}

	async function turn(next: boolean) {
		enabled = next;
		await save(ENABLED_KEY, next);
		enabled = Boolean(entries.get(ENABLED_KEY)?.value);
	}

	async function getModels(again = false) {
		try {
			const started = await fetchWatermarkModels(again);
			modelFetch.follow(started.job_id);
		} catch (error) {
			modelFetch.couldNotStart(faultOr(error, COPY.models.couldNotStart));
		}
	}

	async function forget() {
		try {
			const gone = await forgetWatermarkReads();
			toasts.show(`${gone.removed} watermark results deleted. Sites on your files didn't change.`);
			status = await watermarkStatus().catch(() => status);
		} catch (error) {
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		}
	}

	const line = $derived(
		watermarksStatusLine(
			status,
			enabled,
			status ? runningOn(entries.get(DEVICE_KEY), status.device, runsOn.byFeature.watermarks) : ''
		)
	);
	const needsModels = $derived(enabled && status !== null && !status.ready);

	const morePage: SubPage = $derived({
		title: COPY.more.label,
		keys: [...FIELDS, ...filedUnder(SEARCHABLE, COPY.more.label)],
		body: moreSettings,
		door: COPY.more.action
	});
	const pages = $derived(enabled ? [morePage] : []);
	$effect(() =>
		explainAbsentRows((key) =>
			key === 'watermarks.forget' && status !== null && status.read_files === 0
				? { because: NOTHING_TO_DELETE, near: 'watermarks.status' }
				: null
		)
	);

	const offRows = $derived(namesOf([...morePage.keys, 'watermarks.more'], entries, SEARCHABLE));

	void runsOn.read();
</script>

{#snippet moreSettings()}
	<SettingGroup>
		{#each FIELDS as key (key)}
			{@const entry = entries.get(key)}
			{#if entry}
				<DeviceRow {entry} value={entry.value} onchange={(next) => save(key, next)} />
			{/if}
		{/each}
	</SettingGroup>
	{#if status?.ready && !modelFetch.running}
		<SettingGroup heading={COPY.models.heading} help={COPY.models.help}>
			<ActionRow
				id="watermarks.models"
				label={COPY.models.again}
				help={COPY.models.againHelp}
				action={COPY.models.againPress}
				actionLabel={COPY.models.again}
				onclick={() => void getModels(true)}
			/>
		</SettingGroup>
	{/if}
{/snippet}

<PaneLede text={COPY.lede} />

{#if loadFailed}
	<Problem {failure} message="Sift couldn't load these settings. Reload the page to try again." />
{:else}
	<RecognitionPane
		id="watermarks.status"
		on={enabled}
		status={line}
		statusReady={enabled && status?.ready === true}
		statusCaution={needsModels}
		task="watermarks"
		{pages}
	>
		{#snippet consent()}
			{#if consentEntry}
				<FeatureSwitch entry={consentEntry} on={enabled} onchange={turn} hides={offRows} />
			{/if}
		{/snippet}
		{#snippet work()}
			{#if enabled && status}
				{#if modelFetch.outcome}
					<p>{modelFetch.outcome}</p>
				{/if}
				{#if status.ready}
					<p>{COPY.about}</p>
				{/if}
			{/if}
		{/snippet}
		{#snippet setup()}
			{#if needsModels || (enabled && modelFetch.running)}
				<ActionRow
					id="watermarks.download"
					label={COPY.models.heading}
					help={COPY.models.help}
					action={modelFetch.running ? COPY.models.downloading : COPY.models.download}
					busy={modelFetch.running}
					onclick={() => void getModels(false)}
				>
					{#if modelFetch.running}
						<ProgressBar value={modelFetch.fraction * 100} label={COPY.models.bar} />
						<p class="status">{modelFetch.status}</p>
					{/if}
				</ActionRow>
			{/if}
		{/snippet}
		{#snippet rows()}
			{#if enabled}
				<ActionRow
					id="watermarks.more"
					label={COPY.more.label}
					help={COPY.more.help}
					action={COPY.more.action}
					onclick={() => openPage(morePage)}
				/>
			{/if}
		{/snippet}
		{#snippet danger()}
			{#if status && status.read_files > 0}
				<SettingGroup heading={DANGER_HEADING}>
					<ActionRow
						id="watermarks.forget"
						label={WATERMARK_RESULTS.name}
						help={COPY.forget.help}
						action={COPY.forget.action}
						destructive
						onclick={() => (forgetting = true)}
					/>
				</SettingGroup>
			{/if}
		{/snippet}
	</RecognitionPane>
{/if}

<ConfirmDialog
	bind:open={forgetting}
	title="Delete the watermark results?"
	consequence={'This deletes every watermark result, and the next scan checks your files again. ' +
		"This doesn't remove Sites from your files."}
	confirmLabel="Delete results"
	onconfirm={() => void forget()}
/>

<style>
	.status {
		color: var(--sift-ink-2);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}
</style>
