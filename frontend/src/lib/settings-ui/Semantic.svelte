<script lang="ts">
	/* Search by meaning: the switch, what it runs on, and the two jobs it can be asked to do. */
	import { faultOr } from '$lib/api/fault';
	import { runsOn } from './runs-on.svelte';
	import { onMount, onDestroy } from 'svelte';
	import {
		AssetLink,
		Button,
		ConfirmDialog,
		Problem,
		ProgressBar,
		SettingLink
	} from '$lib/components/common';
	import { ApiError } from '$lib/api/client';
	import {
		fetchSettings,
		refusalOf,
		saveSettings,
		type SettingEntry
	} from '$lib/settings-ui/settings';
	import {
		jobChanges,
		settingChanges,
		WalkingPace,
		whenChanged
	} from '$lib/library/changes.svelte';
	import DeviceRow from './DeviceRow.svelte';
	import { askAgainWhile } from './ask-again.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import FeatureSwitch, { namesOf } from './FeatureSwitch.svelte';
	import { explainAbsentRows, NOTHING_TO_DELETE } from '$lib/settings-ui/settings-anchor.svelte';
	import {
		SEMANTIC_ENABLED_KEY as ENABLED_KEY,
		SEMANTIC_DEVICE_KEY as DEVICE_KEY,
		fetchSemanticModels,
		removeSemanticIndex,
		semanticHeldBack,
		semanticStatus,
		startSemanticSwitch,
		stopSemanticSwitch,
		switchSemanticNow,
		type SemanticStatus,
		type SemanticSwitch
	} from '$lib/search/semantic.svelte';
	// The two runs are followed OUTSIDE this component.
	import { availability, describing, modelFetch } from '$lib/jobs/semantic-runs.svelte';
	import { indexRemoval } from '$lib/jobs/watch-removal.svelte';
	import { inEcoMode, sayLeft } from '$lib/jobs/family';
	import { imports } from '$lib/library/imports.svelte';
	import { joinCounts } from '$lib/entity/entity-counts';
	import { toasts } from '$lib/shell/toasts.svelte';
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
	import ListedOnes, { type ListedPage } from './ListedOnes.svelte';
	import {
		COPY,
		DELETE_INDEX,
		HELD_BACK_ONE,
		HELD_BACK_PAGE,
		HELD_BACK_UNSEEN,
		SEARCHABLE,
		semanticStatusLine,
		switchClearing,
		switchHeldBack,
		switchNotWaitedFor,
		switchOffer,
		switchProgress,
		switchUntried,
		switchWaits
	} from './Semantic.search';

	async function heldBackPage(limit: number, offset: number): Promise<ListedPage> {
		const { total, files } = await semanticHeldBack(limit, offset);
		const items = files.map((one) => ({ key: one.id, id: one.id, name: one.name ?? null }));
		return { total, items };
	}

	/* Which settings belong on the More settings page, and the order they read in. */
	const FIELDS = [DEVICE_KEY];

	let entries = $state<Map<string, SettingEntry>>(new Map());
	let enabled = $state(false);
	let status = $state<SemanticStatus | null>(null);
	let loadFailed = $state(false);
	let failure: unknown = $state(null);
	let removing = $state(false);
	let switchingNow = $state(false);
	let stoppingSwitch = $state(false);
	let switchBusy = $state(false);
	/* Describing the library is no button of this pane's. */
	let generation = 0;

	onMount(() => {
		void load();
		// A run already going is picked up rather than ignored, so opening this screen halfway
		// through one shows the run rather than the button that starts it.
		void modelFetch.resume();
		void indexRemoval.resume();
		void describing.attach();
	});

	/* And again when a setting moves somewhere else: this account in a browser, a second window,
	 * or another admin changing one the installation shares. */
	whenChanged(settingChanges, () => void load());

	/* The move to the new models goes on for hours: its figures follow the tasks while it does. */
	whenChanged(jobChanges, new WalkingPace(readSwitch));

	/* Which device the models run on is told by nothing when Sift knows it, so it is asked for. */
	askAgainWhile(() => enabled && status?.device_checking === true, reread);

	async function reread() {
		const [mine, drawn] = [generation, status];
		const state = await semanticStatus().catch(() => null);
		// A press or a setting that moved meanwhile has read its own, newer answer.
		if (state !== null && mine === generation && status === drawn && !switchBusy) status = state;
	}

	async function readSwitch() {
		const drawn = status;
		const over = drawn?.switch;
		if (switchBusy || !over || (!over.under_way && over.clearing === 0)) return;
		const state = await semanticStatus().catch(() => null);
		// A press or a setting that moved meanwhile has read its own, newer answer.
		if (state !== null && status === drawn && !switchBusy) status = state;
	}

	onDestroy(() => {
		// Only the polling stops. The fetch goes on being followed at module level, which is the
		// whole point of it living there.
		describing.detach();
	});

	async function load() {
		const mine = generation;
		try {
			const sections = await fetchSettings();
			const all = sections.flatMap((section) => section.settings ?? []);
			const state = await semanticStatus();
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
			// Every one of these changes what the feature can report about itself: turning it on
			// does not make it ready, and changing the models makes every described file stale.
			status = await semanticStatus();
		} catch (error) {
			if (entry) entries.set(key, { ...entry, value: previous });
			entries = new Map(entries);
			// The server's own words when it sent any. Choosing a graphics card this installation
			// cannot drive is refused with a sentence saying so, and a generic toast would hide it.
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		}
	}

	/* The switch: the pane follows it at once, and falls back if the save is refused. */
	async function turn(next: boolean) {
		enabled = next;
		await save(ENABLED_KEY, next);
		enabled = Boolean(entries.get(ENABLED_KEY)?.value);
		// The search box offers Smart Search only while it is on, so it hears immediately.
		await availability.refresh();
	}

	async function getModels(again = false) {
		try {
			const started = await fetchSemanticModels(again);
			modelFetch.follow(started.job_id);
		} catch (error) {
			modelFetch.couldNotStart(faultOr(error, COPY.models.couldNotStart));
		}
	}

	async function removeIndex() {
		removing = false;
		try {
			const started = await removeSemanticIndex();
			if (started.job_id) indexRemoval.follow(started.job_id);
		} catch (error) {
			indexRemoval.couldNotStart(faultOr(error, undefined));
		}
	}

	/* Moving the library to the new models: each press, then the status read again. Nothing here
	 * starts by itself, and a library that leaves the offer alone is never asked again. */
	async function pressSwitch(press: () => Promise<unknown>, failed: string) {
		switchBusy = true;
		try {
			await press();
			status = await semanticStatus();
		} catch (error) {
			// The server's own sentence where it gave one: "nothing to switch" says why.
			toasts.show(error instanceof ApiError && error.detail ? error.detail : failed, {
				tone: 'error',
				failure: error
			});
		} finally {
			switchBusy = false;
		}
	}
	const switchOver = $derived(enabled && status?.supported ? (status.switch ?? null) : null);
	/* What the Tasks row draws, kept read while this is on screen: one count and one time left. */
	$effect(() => (switchOver?.under_way ? imports.drawsTasks().done : undefined));
	const switchGoing = $derived(
		switchOver?.under_way
			? switchProgress(
					switchOver,
					imports.tasks?.families?.semantic?.record ?? null,
					inEcoMode(imports.tasks)
				)
			: null
	);
	const leftBehind = $derived(
		switchOver ? switchNotWaitedFor(switchOver.gone, switchOver.unreadable) : null
	);

	/* Where Smart Search stands, in one line under the switch. */
	const line = $derived(
		semanticStatusLine(
			status,
			enabled,
			status ? runningOn(entries.get(DEVICE_KEY), status.device, runsOn.byFeature.semantic) : '',
			describing.status ? { done: describing.done, left: describing.left } : undefined
		)
	);
	const cannotRun = $derived(status !== null && (!status.supported || (enabled && !status.ready)));
	/* Only where the models are what is missing: a stopped GPU is not answered by a download. */
	const needsModels = $derived(enabled && status?.why === 'no_models');

	const morePage: SubPage = $derived({
		title: COPY.more.label,
		/* The hand rows drawn on the page are the ones its search entries are filed under. */
		keys: [...FIELDS, ...filedUnder(SEARCHABLE, COPY.more.label)],
		body: moreSettings,
		door: COPY.more.action
	});
	const pages = $derived(enabled ? [morePage] : []);
	/* The way out is drawn only once there is something to delete. */
	$effect(() =>
		explainAbsentRows((key) =>
			key === 'semantic.forget' && status !== null && status.indexed_frames === 0
				? { because: NOTHING_TO_DELETE, near: 'semantic.status' }
				: key === 'semantic.switch' && status !== null && !status.switch
					? { because: 'This library already uses the newest models.', near: 'semantic.status' }
					: key === 'semantic.download' && status?.ready && !modelFetch.running
						? {
								because: 'Sift already downloaded the Smart Search models.',
								near: 'semantic.status'
							}
						: null
		)
	);

	/* What is drawn only while it is on, for a link landing on it while it is off. */
	const offRows = $derived({
		...namesOf([...morePage.keys, 'semantic.more'], entries, SEARCHABLE),
		'semantic.download': COPY.models.heading
	});

	/* What Automatic settled on, for the status line. */
	runsOn.readOnceKnown(() => enabled && status?.device_checking === true);
</script>

<!-- Beside Describe again while files wait with no task for them. -->
{#snippet heldMenu()}
	<ContextMenuGroup>
		<ContextMenuItem
			label={COPY.switchOver.now}
			icon="swap_horiz"
			onselect={() => (switchingNow = true)}
		/>
	</ContextMenuGroup>
{/snippet}

<!-- The files the switch waits for with no task for them: never tried, and tried without success. -->
{#snippet waitingFor(over: SemanticSwitch)}
	{#if over.untried > 0}<p>{switchUntried(over.untried)}</p>{/if}
	{#if over.held_back > 0}
		{@const only = over.held_back_file}
		<p>
			{#if only}
				{#if only.name}<AssetLink id={only.id}>{only.name}</AssetLink>
				{:else}{HELD_BACK_PAGE.aFile}{/if}
				{HELD_BACK_ONE}
			{:else}
				{switchHeldBack(over.held_back)}
				<ListedOnes
					title={HELD_BACK_PAGE.title}
					door={HELD_BACK_PAGE.press}
					kind="asset"
					load={heldBackPage}
				>
					{HELD_BACK_PAGE.press}
				</ListedOnes>
			{/if}
		</p>
	{/if}
	{#if over.held_back_unseen}<p>{HELD_BACK_UNSEEN}</p>{/if}
{/snippet}

<!-- More settings: what the models run on, and downloading them again. -->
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
		<!-- Named for what pressing it would DO, which is not the same sentence once the files are
		     already here. "Download the models" over models that are on the disk is an instruction to
		     somebody who has already followed it. -->
		<SettingGroup heading={COPY.models.heading} help={COPY.models.help}>
			<ActionRow
				id="semantic.models"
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
	<Problem {failure} message="These settings couldn't be loaded. Reload the page to try again." />
{:else}
	<!-- A device that cannot hold the index gets no switch: not a switch that is off, but a
	     sentence saying no setting will change it. A control that cannot work is worse than an
	     absent one, because pressing it teaches nothing. -->
	{@const consentEntry = status?.supported === false ? undefined : entries.get(ENABLED_KEY)}
	<RecognitionPane
		id="semantic.status"
		on={enabled && status?.supported !== false}
		status={line}
		statusReady={enabled && status?.ready === true && !status.device_checking}
		statusCaution={cannotRun}
		task="smart-search"
		{pages}
	>
		{#snippet consent()}
			<!-- The switch, the same setting Identify's page draws. -->
			{#if consentEntry}
				<FeatureSwitch entry={consentEntry} on={enabled} onchange={turn} hides={offRows} />
			{/if}
		{/snippet}
		{#snippet setup()}
			{#if needsModels || (enabled && status?.supported && modelFetch.running)}
				<!-- Three states, and they must be three. -->
				<ActionRow
					id="semantic.download"
					label={COPY.models.heading}
					help={COPY.models.help}
					action={modelFetch.running ? COPY.models.downloading : COPY.models.download}
					busy={modelFetch.running}
					onclick={() => void getModels(false)}
				>
					{#if modelFetch.running}
						<ProgressBar value={modelFetch.fraction * 100} label={COPY.models.bar} />
						<p class="status">{modelFetch.status}</p>
						<p>{COPY.models.size}</p>
					{/if}
				</ActionRow>
			{/if}
		{/snippet}
		{#snippet work()}
			{#if enabled && status?.supported}
				{#if modelFetch.outcome}
					<p>{modelFetch.outcome}</p>
				{/if}

				<!--
					The bar measures FILES DESCRIBED, not files queued: the run only puts work in the
					queue and finishes in seconds, while the describing goes on for hours.
				-->
				{#if describing.running && describing.fraction !== null}
					<ProgressBar value={describing.fraction * 100} label="Describing your library" />
					<p class="status">
						<!-- The counts' own separator (`joinCounts`), and grouped like every other count. -->
						{joinCounts(
							`${describing.done.toLocaleString()} of ${(describing.done + describing.left).toLocaleString()}`,
							`${Math.round(describing.fraction * 100)}%`
						)}
						&middot; {sayLeft(describing.timeLeft)}
					</p>
					<p>{COPY.leave}</p>
				{:else}
					{#if status.described_by_another_model > 0}
						<!-- The model changed. Those files' numbers are the previous model's: in the index,
						     out of every search until they are described again, and already in the count
						     of what is still to do. -->
						<p>{COPY.previous(status.described_by_another_model)}</p>
					{/if}
					<!--
						Stopped is not finished, and it must not read as either progress or completion.
					-->
					{#if describing.stopped}
						<p>
							{COPY.stopped(describing.left)}
							{COPY.stoppedHow}
							<SettingLink section="tasks" setting="tasks.smart-search.when">
								{COPY.stoppedWhere}
							</SettingLink>.
						</p>
					{:else if describing.outcome}
						<p>{describing.outcome}</p>
					{/if}
				{/if}
			{/if}
		{/snippet}
		{#snippet rows()}
			{#if switchOver && switchOver.reading !== switchOver.target}
				<!-- The offer, or the pass under way: one row, the same place either way. A pass a
				     cancel holds, or with files no task is queued for, is asked for again by the
				     press that began it. -->
				{@const waits = switchOver.under_way && switchWaits(switchOver)}
				{@const going = switchOver.under_way && !waits}
				<ActionRow
					id="semantic.switch"
					label={COPY.switchOver.label}
					help={switchOffer(switchOver)}
					action={going ? COPY.switchOver.now : COPY.switchOver.start}
					busy={switchBusy}
					onclick={() =>
						going
							? (switchingNow = true)
							: void pressSwitch(startSemanticSwitch, COPY.switchOver.couldNotStart)}
					trailingIcon={waits ? 'expand_more' : undefined}
					trailingLabel={waits ? COPY.switchOver.more : undefined}
					trailingMenu={waits ? heldMenu : undefined}
				>
					{#if switchGoing}
						{#if switchGoing.fraction !== null}
							<ProgressBar value={switchGoing.fraction * 100} label={COPY.switchOver.bar} />
						{/if}
						{#if switchGoing.line}<p class="status">{switchGoing.line}</p>{/if}
						{#if switchOver.on_hold}
							<p>{COPY.switchOver.onHold}</p>
						{:else if waits}
							{@render waitingFor(switchOver)}
						{:else if switchOver.running_jobs > 0 || !leftBehind}
							<p>{COPY.leave}</p>
						{/if}
						{#if leftBehind}<p>{leftBehind}</p>{/if}
						<Button tone="secondary" onclick={() => (stoppingSwitch = true)}>
							{COPY.switchOver.stop}
						</Button>
					{/if}
				</ActionRow>
			{:else if switchOver && switchOver.clearing > 0}
				<p>{switchClearing(switchOver.clearing)}</p>
			{/if}
			{#if enabled && status?.supported}
				<ActionRow
					id="semantic.more"
					label={COPY.more.label}
					help={COPY.more.help}
					action={COPY.more.action}
					onclick={() => openPage(morePage)}
				/>
			{/if}
		{/snippet}
		{#snippet danger()}
			{#if status && status.indexed_frames > 0}
				<SettingGroup heading={DANGER_HEADING}>
					<ActionRow
						id="semantic.forget"
						label={DELETE_INDEX.name}
						help={COPY.forget.help}
						action={COPY.forget.action}
						destructive
						busy={indexRemoval.running}
						onclick={() => (removing = true)}
					/>
				</SettingGroup>
			{/if}
		{/snippet}
	</RecognitionPane>
{/if}

<ConfirmDialog
	bind:open={switchingNow}
	title="Switch to the new models now?"
	consequence={COPY.switchOver.nowSays}
	more={COPY.switchOver.nowMore}
	confirmLabel={COPY.switchOver.now}
	onconfirm={() => void pressSwitch(switchSemanticNow, COPY.switchOver.couldNotSwitch)}
/>

<ConfirmDialog
	bind:open={stoppingSwitch}
	title="Stop describing with the new models?"
	consequence={COPY.switchOver.stopHelp}
	confirmLabel={COPY.switchOver.stop}
	onconfirm={() => void pressSwitch(stopSemanticSwitch, COPY.switchOver.couldNotStop)}
/>

<ConfirmDialog
	bind:open={removing}
	title="Delete the Smart Search index?"
	consequence={'Every description Sift created is deleted, and nothing else in your library ' +
		'changes. To use Smart Search again, Sift has to describe every file again.'}
	confirmLabel="Delete index"
	onconfirm={() => void removeIndex()}
/>

<style>
	/* The percentage beside the bar. Tabular figures so the number does not jitter sideways as
	   it climbs, which is the whole reason a progress reading is hard to read. */
	.status {
		color: var(--sift-ink-2);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}
</style>
