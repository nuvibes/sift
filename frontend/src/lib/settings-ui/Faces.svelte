<script lang="ts">
	import { runsOn } from './runs-on.svelte';
	import { filesSaid } from '$lib/entity/entity-counts';
	import { onMount } from 'svelte';
	import AssetLink from '$lib/components/common/AssetLink.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import {
		fetchSettings,
		refusalOf,
		saveSettings,
		type SettingEntry
	} from '$lib/settings-ui/settings';
	import { jobChanges, settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import SettingRow from './SettingRow.svelte';
	import DeviceRow from './DeviceRow.svelte';
	import { askAgainWhile } from './ask-again.svelte';
	import FeatureSwitch, { namesOf } from './FeatureSwitch.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import PaneLede from './PaneLede.svelte';
	import ActionRow from './ActionRow.svelte';
	import FacesLists from './FacesLists.svelte';
	import RecognitionPane, {
		DANGER_HEADING,
		runningOn,
		openPage,
		type SubPage
	} from './RecognitionPane.svelte';
	import { filedUnder } from './drilldown.svelte';
	import ListedOnes from './ListedOnes.svelte';
	import { explainAbsentRows } from '$lib/settings-ui/settings-anchor.svelte';
	import { COPY, DELETE_FACE_DATA, SEARCHABLE, facesStatus } from './Faces.search';
	import {
		FACES_ENABLED_KEY as ENABLED_KEY,
		FACES_DEVICE_KEY as DEVICE_KEY,
		faceSettings,
		fetchModels,
		forgetFaces,
		regroupFaces,
		scanLibrary,
		stopScanning,
		sweep,
		type FaceSettings
	} from '$lib/people/faces.svelte';
	import { modelFetch } from '$lib/people/faces-runs.svelte';
	import { faceRemoval } from '$lib/jobs/watch-removal.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { GREYED } from '$lib/tips/greyed';

	const THOROUGH_KEY = 'faces.effort';

	const MORE_GROUPS: { heading: string; keys: string[] }[] = [
		{
			heading: COPY.groups.device,
			keys: [DEVICE_KEY, 'faces.model']
		},
		{
			heading: COPY.groups.finding,
			keys: ['faces.minimum_quality', 'faces.file_budget_seconds']
		}
	];

	const MORE_KEYS = MORE_GROUPS.flatMap((group) => group.keys);

	let entries = $state<Map<string, SettingEntry>>(new Map());

	const consentEntry = $derived(entries.get(ENABLED_KEY));
	let enabled = $state(false);
	let feature = $state<FaceSettings | null>(null);
	const status = $derived(
		facesStatus(
			feature,
			enabled,
			feature ? runningOn(entries.get(DEVICE_KEY), feature.device, runsOn.byFeature.faces) : ''
		)
	);
	const caution = $derived(
		enabled && feature !== null && (!feature.ready || Boolean(feature.device_problem))
	);

	let loadFailed = $state(false);
	let forgetOpen = $state(false);
	let sweepFailed = $state(false);
	let stopping = $state(false);

	let regrouping = $state(false);

	async function regroup() {
		regrouping = true;
		try {
			await regroupFaces();
			toasts.show(COPY.regroup.started, { tone: 'success' });
		} catch {
			toasts.show(COPY.regroup.failed, { tone: 'error' });
		} finally {
			regrouping = false;
		}
	}

	let generation = 0;

	onMount(() => {
		void load();
		sweep.announceWith((message) => toasts.show(message, { tone: 'success' }));
		void sweep.resume();
		void modelFetch.resume();
		void faceRemoval.resume();
	});

	$effect(() =>
		explainAbsentRows((key) => {
			if (feature === null) return null;
			const startable = feature.ready && !feature.device_problem;
			if (key === 'faces.sweep' && sweep.jobId === null) {
				return { because: COPY.sweep.notRunning, near: startable ? 'faces.rescan' : undefined };
			}
			const waiting =
				(key === 'faces.rescan' && !startable) ||
				(key === 'faces.models' && (!feature.ready || modelFetch.running));
			if (!waiting) return null;
			const row = key === 'faces.rescan' ? COPY.rescan.label : COPY.models.again;
			return {
				because: COPY.models.notReady(row),
				near: enabled ? 'faces.download' : 'faces.scan'
			};
		})
	);

	whenChanged(settingChanges, () => void load());
	whenChanged(jobChanges, () => void reread());

	askAgainWhile(
		() => enabled && (feature?.counted === false || feature?.device_checking === true),
		reread
	);

	async function reread() {
		const mine = generation;
		const state = await faceSettings().catch(() => null);
		if (state !== null && mine === generation) feature = state;
	}

	$effect(() => {
		if (modelFetch.outcome !== null) feature = modelFetch.settled ?? feature;
	});

	async function load() {
		const mine = generation;
		try {
			const sections = await fetchSettings();
			const all = sections.flatMap((section) => section.settings ?? []);
			const state = await faceSettings();
			if (mine !== generation) return;
			entries = new Map(all.map((entry) => [entry.key, entry]));
			enabled = Boolean(entries.get(ENABLED_KEY)?.value);
			feature = state;
			loadFailed = false;
		} catch {
			if (mine === generation) loadFailed = true;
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
			if (key === ENABLED_KEY) feature = await faceSettings();
		} catch (error) {
			if (entry) entries.set(key, { ...entry, value: previous });
			entries = new Map(entries);
			toasts.show(refusalOf(error), { tone: 'error' });
		}
	}

	async function turn(next: boolean) {
		enabled = next;
		await save(ENABLED_KEY, next);
		enabled = Boolean(entries.get(ENABLED_KEY)?.value);
	}

	async function scanEverything(everything = false) {
		sweepFailed = false;
		try {
			sweep.follow(await scanLibrary({ everything }));
		} catch {
			sweepFailed = true;
		}
	}

	async function stopScanningEverything() {
		if (!sweep.jobId || stopping) return;
		stopping = true;
		try {
			await stopScanning(sweep.jobId);
		} catch {
			toasts.show("Sift couldn't cancel the scan", { tone: 'error' });
		} finally {
			stopping = false;
		}
	}

	async function fetchTheModels(again = false) {
		try {
			modelFetch.follow(await fetchModels(again));
		} catch {
			modelFetch.couldNotStart(COPY.models.couldNotStart);
		}
	}

	async function forget() {
		try {
			faceRemoval.follow(await forgetFaces());
		} catch {
			faceRemoval.couldNotStart();
		}
	}

	const morePage: SubPage = $derived({
		title: COPY.more.label,
		keys: [...MORE_KEYS, ...filedUnder(SEARCHABLE, COPY.more.label)],
		body: moreSettings,
		door: COPY.more.action
	});
	const pages = $derived(enabled ? [morePage] : []);
	const offRows = $derived(
		namesOf([...morePage.keys, THOROUGH_KEY, 'faces.more', 'faces.starters'], entries, SEARCHABLE)
	);

	runsOn.readOnceKnown(() => enabled && feature?.device_checking === true);
</script>

{#snippet moreSettings()}
	{#each MORE_GROUPS as group (group.heading)}
		<SettingGroup heading={group.heading}>
			{#each group.keys as key (key)}
				{@const entry = entries.get(key)}
				{#if entry}
					{#if key === DEVICE_KEY}
						<DeviceRow {entry} value={entry.value} onchange={(next) => save(key, next)} />
					{:else}
						<SettingRow
							{entry}
							value={entry.value}
							onchange={(next: unknown) => void save(key, next)}
						/>
					{/if}
				{/if}
			{/each}
		</SettingGroup>
	{/each}
	<SettingGroup>
		<ActionRow
			id="faces.regroup"
			label={COPY.regroup.label}
			help={COPY.regroup.help}
			action={regrouping ? COPY.regroup.busy : COPY.regroup.action}
			busy={regrouping}
			onclick={() => void regroup()}
		/>
		{#if feature?.ready && !feature.device_problem}
			<ActionRow
				id="faces.rescan"
				label={COPY.rescan.label}
				help={COPY.rescan.help}
				action={COPY.rescan.action}
				disabled={sweep.jobId !== null}
				why={sweep.jobId === null ? '' : GREYED.scanRunning}
				disclosure={COPY.rescan.more}
				onclick={() => void scanEverything(true)}
			/>
			{#if sweepFailed}
				<Problem message="Sift couldn't start the scan." />
			{/if}
		{/if}
	</SettingGroup>
	{#if feature?.ready && !modelFetch.running}
		<SettingGroup heading={COPY.models.label} help={COPY.models.help}>
			<ActionRow
				id="faces.models"
				label={COPY.models.again}
				help={COPY.models.againHelp}
				action={COPY.models.againPress}
				actionLabel={COPY.models.again}
				onclick={() => void fetchTheModels(true)}
			/>
		</SettingGroup>
	{/if}
{/snippet}

<PaneLede text={COPY.lede} />

{#if loadFailed}
	<Problem message="Sift couldn't load these settings. Reload the page to try again." />
{:else}
	<RecognitionPane
		id="faces.scan"
		on={enabled}
		{status}
		statusReady={enabled &&
			feature?.ready === true &&
			!feature.device_problem &&
			!feature.device_checking}
		statusCaution={caution}
		task="faces"
		{pages}
	>
		{#snippet consent()}
			{#if consentEntry}
				<FeatureSwitch entry={consentEntry} on={enabled} onchange={turn} hides={offRows} />
			{/if}
		{/snippet}
		{#snippet work()}
			{#if enabled && feature}
				{#if feature.measured_by_another_model > 0}
					<p>
						{filesSaid(feature.measured_by_another_model)} still {feature.measured_by_another_model ===
						1
							? 'has'
							: 'have'} faces from the previous model. Sift processes them again with the new model using
						the face pictures it saved.
					</p>
				{/if}
				{#if feature.references_without_pictures > 0}
					<p>
						{#if feature.references_without_pictures === 1}
							1 imported face doesn't have a picture, so the new model can't use it.
						{:else}
							{feature.references_without_pictures.toLocaleString()} imported faces don't have pictures,
							so the new model can't use them.
						{/if}
						Import a facial fingerprints file that uses the new model.
					</p>
				{/if}
				{#if feature.device_problem}
					<p>
						Facial recognition is paused because Sift can't use the device you chose. Choose CPU or
						another GPU in More settings &gt; Run recognition on.
					</p>
				{/if}
				{#if modelFetch.outcome && !modelFetch.running}
					<p>{modelFetch.outcome}</p>
				{/if}
			{/if}
		{/snippet}
		{#snippet setup()}
			{#if enabled && feature && !feature.ready}
				<ActionRow
					id="faces.download"
					label={COPY.models.label}
					help={COPY.models.help}
					action={modelFetch.running ? COPY.models.downloading : COPY.models.download}
					busy={modelFetch.running}
					onclick={() => void fetchTheModels()}
				>
					{#if modelFetch.running}
						<ProgressBar value={modelFetch.fraction * 100} label={COPY.models.bar} />
						<p class="status">{modelFetch.status}</p>
						<p class="small">{COPY.models.size}</p>
					{/if}
				</ActionRow>
			{:else if enabled && feature?.ready && !feature.device_problem && sweep.jobId}
				<ActionRow
					id="faces.sweep"
					label={COPY.sweep.label}
					help={COPY.sweep.leave}
					action={stopping ? COPY.sweep.canceling : COPY.sweep.cancel}
					busy={stopping}
					onclick={() => void stopScanningEverything()}
				>
					{#if sweep.total}
						<ProgressBar value={(sweep.done / sweep.total) * 100} label="Scanning for faces" />
						<p class="status">
							{sweep.scanned} of {filesSaid(sweep.total)} scanned. {COPY.timeLeft(sweep.timeLeft)}.
						</p>
					{:else}
						<p class="status">
							{#if sweep.left > 0}
								{sweep.left}
								{sweep.left === 1 ? 'file' : 'files'} left to scan. {COPY.timeLeft(sweep.timeLeft)}.
							{:else}
								Finding the files to scan&hellip;
							{/if}
						</p>
					{/if}
					{#if sweep.failed > 0}
						<p class="status">
							{#if sweep.failed === 1}
								{#if sweep.unread?.id && sweep.unread.name}
									<AssetLink id={sweep.unread.id}>{sweep.unread.name}</AssetLink>
								{:else}{COPY.sweep.aFile}{/if}
								{COPY.sweep.couldNotRead}
							{:else}{COPY.sweep.couldNotReadMany(sweep.failed)}{/if}
							{#if sweep.problem}{sweep.problem}{/if}
							{#if sweep.failed > 1}
								<ListedOnes
									title={COPY.sweep.unreadPage}
									door={COPY.sweep.showWhich}
									kind="asset"
									load={(limit, offset) => sweep.readUnread(limit, offset)}
								>
									{COPY.sweep.showWhich}
								</ListedOnes>
							{/if}
						</p>
					{/if}
				</ActionRow>
			{/if}
		{/snippet}
		{#snippet thorough()}
			{@const entry = entries.get(THOROUGH_KEY)}
			{#if entry}
				<SettingRow
					{entry}
					value={entry.value}
					onchange={(next: unknown) => void save(THOROUGH_KEY, next)}
				/>
			{/if}
		{/snippet}
		{#snippet rows()}
			{#if enabled}
				<ActionRow
					id="faces.more"
					label={COPY.more.label}
					help={COPY.more.help}
					action={COPY.more.action}
					onclick={() => openPage(morePage)}
				/>
			{/if}
		{/snippet}
		{#snippet always()}
			<FacesLists {enabled} {entries} {consentEntry} {save} />
		{/snippet}
		{#snippet danger()}
			<SettingGroup heading={DANGER_HEADING}>
				<ActionRow
					id="faces.forget"
					label={COPY.forget.label}
					help={COPY.forget.help}
					action={DELETE_FACE_DATA.name}
					destructive
					busy={faceRemoval.running}
					onclick={() => (forgetOpen = true)}
				/>
			</SettingGroup>
		{/snippet}
	</RecognitionPane>
{/if}

<ConfirmDialog
	bind:open={forgetOpen}
	title="Delete all face data?"
	consequence={'This permanently deletes every face Sift found, every facial fingerprint and every ' +
		'face picture. To find the faces again, Sift needs to scan ' +
		'your library again.'}
	more="This keeps names you added yourself, and doesn't change your files."
	confirmLabel="Delete face data"
	onconfirm={() => void forget()}
/>

<style>
	.small {
		font: var(--text-body-sm);
	}

	.status {
		margin: 0;
		color: var(--sift-ink-3);
	}
</style>
