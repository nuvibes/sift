<script lang="ts">
	/* Recognizing faces. The switch is a consent gate: nothing loads or is written until it is on. */
	import { runsOn } from './runs-on.svelte';
	import { filesSaid } from '$lib/entity/entity-counts';
	import { onMount } from 'svelte';
	import { AssetLink, ConfirmDialog, Problem, ProgressBar } from '$lib/components/common';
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
	// The download is followed OUTSIDE this component.
	import { modelFetch } from '$lib/people/faces-runs.svelte';
	import { faceRemoval } from '$lib/jobs/watch-removal.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { GREYED } from '$lib/tips/greyed';

	/* Which settings this screen draws, by key, in order: each is worded by its declaration. */
	/** The one dial on the page itself: how much of each video Sift checks. */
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

	/** Every key the More settings page draws, so a deep link to one opens the page first. */
	const MORE_KEYS = MORE_GROUPS.flatMap((group) => group.keys);

	let entries = $state<Map<string, SettingEntry>>(new Map());

	/* Read here: a const tag in the markup must be the immediate child of a block. */
	const consentEntry = $derived(entries.get(ENABLED_KEY));
	let enabled = $state(false);
	// Not called `state`: that name shadows the `$state` rune in this file's own scope.
	let feature = $state<FaceSettings | null>(null);
	/* Where recognition stands, in one line under the switch, every number the server's. */
	const status = $derived(
		facesStatus(
			feature,
			enabled,
			feature ? runningOn(entries.get(DEVICE_KEY), feature.device, runsOn.byFeature.faces) : ''
		)
	);
	/* Switched on and unable to run: no models, or a device it cannot use. */
	const caution = $derived(
		enabled && feature !== null && (!feature.ready || Boolean(feature.device_problem))
	);

	let loadFailed = $state(false);
	let forgetOpen = $state(false);
	/* The sweep is followed by `sweep`, which outlives this screen; only the press's state is here. */
	let sweepFailed = $state(false);
	let stopping = $state(false);

	/* Rebuilding the piles. See the section it draws in: it is a one-off job like the rebuilds on
	   Maintenance, and it is here because every dial that decides HOW faces are grouped is here. */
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

	/* Bumped by every write, so a read still in flight cannot put back a value from before a press. */
	let generation = 0;

	onMount(() => {
		void load();
		// A sweep already going is picked up rather than ignored, so opening this screen halfway
		// through a run shows the run rather than the button that starts one.
		sweep.announceWith((message) => toasts.show(message, { tone: 'success' }));
		void sweep.resume();
		// The same for the model download: started here, left running, joined again on the way back.
		void modelFetch.resume();
		void faceRemoval.resume();
	});

	/* The row that follows a scan of every file is drawn only while one runs. */
	$effect(() =>
		explainAbsentRows((key) => {
			if (feature === null) return null;
			const startable = feature.ready && !feature.device_problem;
			if (key === 'faces.sweep' && sweep.jobId === null) {
				return { because: COPY.sweep.notRunning, near: startable ? 'faces.rescan' : undefined };
			}
			/* The two rows drawn only once the models are here: the press that brings them is
			   rung in their place, or the switch where recognition is off. */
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

	/* Read again when a setting changes elsewhere: nothing here is held unsaved. */
	whenChanged(settingChanges, () => void load());
	/* How many files are scanned, waiting or failed is written per file by the scans, which the
	   queue reports: the counts on this pane follow the jobs bell while it is open, rather than
	   reading only when the pane opens. */
	whenChanged(jobChanges, () => void reread());

	/* What the server is still working out is told by nothing when it lands, so it is asked for. */
	askAgainWhile(
		() => enabled && (feature?.counted === false || feature?.device_checking === true),
		reread
	);

	async function reread() {
		const mine = generation;
		const state = await faceSettings().catch(() => null);
		// A press meanwhile has read its own, newer answer.
		if (state !== null && mine === generation) feature = state;
	}

	/* The server's answer once a download has ended, drawn without asking again. */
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
			// The switch changes what the feature can report about itself, so the status line is
			// re-read rather than guessed at: turning it on does not make it ready.
			if (key === ENABLED_KEY) feature = await faceSettings();
		} catch (error) {
			if (entry) entries.set(key, { ...entry, value: previous });
			entries = new Map(entries);
			// The server's own words when it sent any. Choosing a graphics card this installation
			// cannot drive is refused with a sentence saying so, and a generic toast would hide it.
			toasts.show(refusalOf(error), { tone: 'error' });
		}
	}

	/* The switch: the pane follows it at once, and falls back if the save is refused. */
	async function turn(next: boolean) {
		enabled = next;
		await save(ENABLED_KEY, next);
		enabled = Boolean(entries.get(ENABLED_KEY)?.value);
	}

	/* Start a sweep and follow it, so the press says what the job queued, nothing included. */
	async function scanEverything(everything = false) {
		sweepFailed = false;
		try {
			sweep.follow(await scanLibrary({ everything }));
		} catch {
			sweepFailed = true;
		}
	}

	/* Stop the sweep and everything it queued. */
	async function stopScanningEverything() {
		if (!sweep.jobId || stopping) return;
		stopping = true;
		try {
			await stopScanning(sweep.jobId);
		} catch {
			toasts.show("Couldn't cancel the scan", { tone: 'error' });
		} finally {
			stopping = false;
		}
	}

	/* Ask for the models. The job is followed by the module above, which the first run also
	   watches, so both screens read one download rather than each polling it. */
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

	/* The page one level in. Declared as a value, so the row that opens it and the claim that
	   lets a deep link open it first are about the same page. */
	const morePage: SubPage = $derived({
		title: COPY.more.label,
		/* The hand rows drawn on the page are the ones its search entries are filed under. */
		keys: [...MORE_KEYS, ...filedUnder(SEARCHABLE, COPY.more.label)],
		body: moreSettings,
		door: COPY.more.action
	});
	const pages = $derived(enabled ? [morePage] : []);
	/* What is drawn only while recognition is on, for a link landing on it while it is off. */
	const offRows = $derived(
		namesOf([...morePage.keys, THOROUGH_KEY, 'faces.more', 'faces.starters'], entries, SEARCHABLE)
	);

	/* What Automatic settled on, for the status line. */
	runsOn.readOnceKnown(() => enabled && feature?.device_checking === true);
</script>

<!-- More settings: for somebody tuning recognition. Every registered row is the setting's own. -->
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
	<!--
		Rebuilding the groups and identifying everything again: the two acts that apply a change made
		above to what is already there, so they sit under the settings.
	-->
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
				<Problem message="Couldn't start the scan." />
			{/if}
		{/if}
	</SettingGroup>
	{#if feature?.ready && !modelFetch.running}
		<!-- Named for what pressing it would DO, which is not the same sentence once the files are
		     already here. -->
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
	<Problem message="These settings couldn't be loaded. Reload the page to try again." />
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
			<!-- The switch, the same setting Identify's page draws. -->
			{#if consentEntry}
				<FeatureSwitch entry={consentEntry} on={enabled} onchange={turn} hides={offRows} />
			{/if}
		{/snippet}
		{#snippet work()}
			{#if enabled && feature}
				{#if feature.measured_by_another_model > 0}
					<!-- The family changed. -->
					<p>
						{filesSaid(feature.measured_by_another_model)} still {feature.measured_by_another_model ===
						1
							? 'has'
							: 'have'} faces measured by the previous model. The task Measuring faces with the chosen
						model measures those faces again from the face crops Sift kept, without opening your files.
					</p>
				{/if}
				{#if feature.references_without_pictures > 0}
					<!-- THE ONE PLACE THE WORD "REFERENCE" IS STILL SAID TO A PERSON. -->
					<p>
						{#if feature.references_without_pictures === 1}
							1 face from a file of facial fingerprints was imported without its picture. The chosen
							model can't measure that face, so the face no longer helps recognize anyone.
						{:else}
							{feature.references_without_pictures.toLocaleString()} faces from a file of facial fingerprints
							were imported without their pictures. The chosen model can't measure those faces, so they
							no longer help recognize anyone.
						{/if}
						Import a facial fingerprints file created with the chosen model.
					</p>
				{/if}
				{#if feature.device_problem}
					<!-- No scan at all. -->
					<p>
						Face recognition is paused, because Sift can't use the device you chose. Choose CPU or
						another GPU in More settings > Run recognition on.
					</p>
				{/if}
				{#if modelFetch.outcome && !modelFetch.running}
					<p>{modelFetch.outcome}</p>
				{/if}
			{/if}
		{/snippet}
		{#snippet setup()}
			{#if enabled && feature && !feature.ready}
				<!--
					The one control on this screen that makes this device reach the internet, so it is
					a deliberate press rather than something that happens on enabling.
				-->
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
						<!-- One sentence, from the watcher, which knows a download no worker has picked
						     up yet from one that is under way. -->
						<p class="status">{modelFetch.status}</p>
						<p class="small">{COPY.models.size}</p>
					{/if}
				</ActionRow>
			{:else if enabled && feature?.ready && !feature.device_problem && sweep.jobId}
				<!-- A scan of every file again, started under More settings, followed HERE: this is the
				     page a person comes back to, and a bar one page in is a bar nobody sees. The
				     ordinary scans are the task's, and its When row says what they are doing. -->
				<ActionRow
					id="faces.sweep"
					label={COPY.sweep.label}
					help={COPY.sweep.leave}
					action={stopping ? COPY.sweep.canceling : COPY.sweep.cancel}
					busy={stopping}
					onclick={() => void stopScanningEverything()}
				>
					{#if sweep.total}
						<!-- A bar only once the total is fixed. Until then a falling count, because the
						     denominator is still being discovered and a bar built on it would go
						     backwards. The estimate arrives a minute in and not before: it is the rate
						     over the last minute, and two readings seconds apart is a guess. -->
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
					<!-- A failure leaves the queue exactly as a finished scan does, so without this the
					     bar counted files that were never opened. The reason comes from the task,
					     because it is the only part anybody can act on. -->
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
	consequence={'Every face Sift found, everything it learned from the ones you confirmed, and ' +
		"every face crop is deleted. This can't be undone, and finding the faces again means " +
		'scanning the library again.'}
	more="Names you added by hand stay, and your files aren't touched."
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
