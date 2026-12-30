<script lang="ts">
	/* Import tasks, on the Tasks tab of Tasks and Activity: Scan, Generate and Identify. */
	import { onMount, type Snippet } from 'svelte';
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
	import RecognitionSection from './RecognitionSection.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import ImportingFolders from './ImportingFolders.svelte';
	import { drilldown } from './drilldown.svelte';
	import {
		GENERATE_KEYS,
		GENERATE_PRODUCTS,
		IDENTIFY_PRODUCTS,
		SCAN_KEYS,
		fetchBuildSheet,
		foldersOutOfReach,
		retryBuild,
		type BuildRow,
		type BuildSheet as Sheet
	} from '$lib/library/importing';
	import { Button, HistorySentence, Note, SettingLink } from '$lib/components/common';
	import { pieceOf, place, type ToastPiece } from '$lib/components/common/toast-pieces';
	import { resolveAddress, settingsPath } from './sections';
	import { inEcoMode } from '$lib/jobs/family';
	import { endSaid } from '$lib/jobs/standing';
	import { Queue } from '$lib/jobs/queue.svelte';
	import { STAGES, taskList, type TaskView } from '$lib/jobs/tasks.svelte';
	import { COPY as TASKS } from './ScheduledTasks.search';
	import TaskWhen from './TaskWhen.svelte';
	import TasksLeftOut from './TasksLeftOut.svelte';
	import { leftOut } from '$lib/jobs/left-out.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { COPY } from './Importing.search';
	import { momentary } from '$lib/tips/greyed';

	/* What is in a hover clip. Owned by the server's performance module, a question about the
	   way in. */
	const PREVIEW_SHAPE_KEY = 'performance.preview_shape';

	interface Props {
		/** The settings a task's When leaves meaningful, drawn under its row by the Tasks pane. */
		rows?: Snippet<[TaskView]>;
		/** What the Tasks pane draws under the stages, before the folders: Other tasks. */
		after?: Snippet;
	}

	let { rows, after }: Props = $props();

	/* The stages in the order work happens to a file, as the server lists them. */
	const stages = $derived(
		STAGES.map((id) => taskList.row(id)).filter((one): one is TaskView => one !== undefined)
	);

	let entries = $state<Map<string, SettingEntry>>(new Map());
	/* The counts under each stage. Re-read after every switch, because what is missing changes with
	   what is switched on: turning previews on makes every file without one part of Generate. */
	let sheet = $state<Sheet | null>(null);
	/* The library folders a scan can't read now, each by name and a way to Folders. */
	let outOfReach = $state<ToastPiece[]>([]);
	const FOLDERS = settingsPath(resolveAddress('library'));
	let retrying = $state<string | null>(null);
	let generation = 0;
	/* Activity's page: whether Sift is in eco mode, which every time says. */
	const activity = new Queue();

	onMount(() => {
		void load();
		void taskList.ensure();
	});

	/* As work moves, the counts and the time beside them move with it. */
	whenChanged(jobChanges, new WalkingPace(load));

	/* And again when a setting moves somewhere else: this account in a browser, a second window,
	 * or another admin changing one the installation shares. */
	whenChanged(settingChanges, () => void load());

	async function load() {
		const mine = generation;
		void activity.refresh();
		try {
			const sections = await fetchSettings();
			const all = sections.flatMap((section) => section.settings ?? []);
			// Without the folders the note keeps what it last knew.
			const [read, away] = await Promise.all([
				fetchBuildSheet(),
				foldersOutOfReach().catch(() => null)
			]);
			if (mine !== generation) return;
			if (away) outOfReach = away.map((folder) => place(folder.name, FOLDERS));
			entries = new Map(all.map((entry) => [entry.key, entry]));
			sheet = read;
		} catch {
			// Left as it was. A pane that blanked itself over one dropped request would hide every
			// switch on it, and the switches are the point.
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
			sheet = await fetchBuildSheet();
		} catch (error) {
			if (entry) entries.set(key, { ...entry, value: previous });
			entries = new Map(entries);
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		}
	}

	function rowsFor(keys: readonly string[]) {
		return keys.map((key) => entries.get(key)).filter((entry) => entry !== undefined);
	}

	/** The sheet's rows for one stage, in the server's order. Empty until the sheet has been read. */
	function rowsOf(products: readonly string[]): BuildRow[] {
		return (sheet?.rows ?? []).filter((row) => products.includes(row.key));
	}

	/* A product's label inside a sentence: a name keeps its capitals. */
	function inSentence(label: string): string {
		return label === 'Smart Search' ? label : label.toLocaleLowerCase();
	}

	/* One product's name, agreeing with the number in front of it. */
	function naming(label: string, files: number): string {
		const lower = inSentence(label);
		return files === 1 && lower.endsWith('s') ? lower.slice(0, -1) : lower;
	}

	/* What a stage's row says beside its button: how many of EACH thing is missing, by name, and
	 * how long the ones queued take, and then all the scan has still to bring. */
	function countNote(products: readonly string[], stage: string): string | undefined {
		if (sheet === null) return undefined;
		const missing = rowsOf(products).filter((row) => row.files > 0);
		// Nothing missing is not the word for files that were tried and could not be made: those
		// are the row's foot line, and a note beside it would contradict it.
		if (missing.length === 0)
			return cannotIn(products).length > 0 || underWay(stage) ? undefined : COPY.nothingMissing;
		const parts = missing.map(
			(row) => `${row.files.toLocaleString()} ${naming(row.label, row.files)}`
		);
		const record = taskList.row(stage)?.record;
		const eco = inEcoMode(activity.page);
		const about = endSaid(record?.ends ?? record?.would_take, eco);
		if (!record || !about) return `${parts.join(', ')}.`;
		// A sentence of its own (Calculating, or why it stopped) rather than a range.
		const said = /^[A-Z]/.test(about)
			? COPY.untimed(parts.join(', '), about)
			: COPY.about(parts.join(', '), about);
		if (!record.with_the_read) return said;
		// These files, and then the ones the scan has still to bring: two times for two things.
		return COPY.alsoComing(said, endSaid(record.with_the_read, eco));
	}

	/** Whether a stage's task runs or has runs queued, so nothing missing yet is not up to date. */
	function underWay(stage: string): boolean {
		const task = taskList.row(stage);
		return task !== undefined && (task.record.state === 'working' || task.record.waiting > 0);
	}

	/** The products in a stage a run has given up on, with how many files each. */
	function cannotIn(products: readonly string[]): BuildRow[] {
		return rowsOf(products).filter((row) => row.cannot > 0);
	}

	/** Forget what a product gave up on, so its files are offered again. Queues nothing. */
	async function retry(key: string) {
		if (retrying) return;
		retrying = key;
		try {
			await retryBuild([key]);
			sheet = await fetchBuildSheet();
			void leftOut.read();
		} catch (error) {
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		} finally {
			retrying = null;
		}
	}

	/* What the Scan stage says under its row. During a scan the count of files waiting to be read
	   is the scan's own backlog, so it is said as one rather than as a fault that is growing. */
	const scanNote = $derived.by(() => {
		if (sheet === null) return undefined;
		const queued = underWay('scan');
		if (outOfReach.length > 0) return COPY.scan.outOfReach(sheet.unread, outOfReach, queued);
		if (sheet.unread === 0) return queued ? undefined : COPY.scan.nothingWaiting;
		return COPY.scan.waiting(sheet.unread, queued);
	});

	/* Each stage's Edit page. Opened by its row's Edit, and by a deep link to any row on it: the
	   settings the page holds are claimed, so a link names the setting and the page opens first. */
	function openScan(): void {
		drilldown.open(COPY.scan.pageTitle, scanPage, COPY.edit);
	}
	function openGenerate(): void {
		drilldown.open(COPY.generate.pageTitle, generatePage, COPY.edit);
	}
	function openIdentify(): void {
		drilldown.open(COPY.identify.pageTitle, identifyPage, COPY.edit);
	}
	$effect(() => drilldown.own([...SCAN_KEYS], openScan));
	$effect(() => drilldown.own([...GENERATE_KEYS, PREVIEW_SHAPE_KEY], openGenerate));
	/* Identify's page says where each recognition feature stands, as one group the search finds by
	   name. Each switch is on its feature's own pane (`sections.ts` sends a link to one there). */
	const RECOGNITION_GROUP = 'importing.recognition';
	$effect(() => drilldown.own([RECOGNITION_GROUP], openIdentify));
</script>

{#snippet scanPage()}
	{#each rowsFor([...SCAN_KEYS]) as entry (entry.key)}
		<SettingRow {entry} value={entry.value} onchange={(value) => save(entry.key, value)} />
	{/each}
{/snippet}

{#snippet generatePage()}
	{#each rowsFor(GENERATE_KEYS) as entry (entry.key)}
		<SettingRow {entry} value={entry.value} onchange={(value) => save(entry.key, value)} />
	{/each}
	<!-- What is IN a hover clip, once there is one. A choice rather than a switch, and it sits
	     under the switches that decide whether a clip exists at all. -->
	{#each rowsFor([PREVIEW_SHAPE_KEY]) as entry (entry.key)}
		<SettingRow {entry} value={entry.value} onchange={(value) => save(entry.key, value)} />
	{/each}
{/snippet}

{#snippet identifyPage()}
	<!-- recognition switches -->
	<RecognitionSection />
{/snippet}

<!-- Each stage's Edit, before its Run now. -->
{#snippet scanEdit()}
	<Button
		id="importing.scan-settings"
		icon="edit"
		onclick={openScan}
		aria-label={COPY.editStage(COPY.scan.heading)}
	>
		{COPY.edit}
	</Button>
{/snippet}
{#snippet generateEdit()}
	<Button
		id="importing.generate-settings"
		icon="edit"
		onclick={openGenerate}
		aria-label={COPY.editStage(COPY.generate.heading)}
	>
		{COPY.edit}
	</Button>
{/snippet}
{#snippet identifyEdit()}
	<Button
		id="importing.identify-settings"
		icon="edit"
		onclick={openIdentify}
		aria-label={COPY.editStage(COPY.identify.heading)}
	>
		{COPY.edit}
	</Button>
{/snippet}

<!-- What each stage still has to do, on its row's foot line after the task's own facts. -->
{#snippet scanFacts()}
	{#if typeof scanNote === 'string'}
		<span class="count sentence" data-count="scan">{scanNote}</span>
	{:else if scanNote}
		<span class="count sentence" data-count="scan">
			<HistorySentence pieces={scanNote.map(pieceOf)} />
		</span>
	{/if}
{/snippet}
{#snippet generateFacts()}
	{@const note = countNote(GENERATE_PRODUCTS, 'generate')}
	{#if note}
		<span class="count sentence" data-count="generate">{note}</span>
	{/if}
	{@render gaveUp(GENERATE_PRODUCTS, COPY.generate.cannot)}
{/snippet}
{#snippet identifyFacts()}
	{@const note = countNote(IDENTIFY_PRODUCTS, 'identify')}
	{#if note}
		<span class="count sentence" data-count="identify">{note}</span>
	{/if}
	{@render gaveUp(IDENTIFY_PRODUCTS, COPY.identify.cannot)}
{/snippet}

<!--
	The files a product gave up on (one that will not decode, one with no frame to cut) are their own
	line, never folded into the count: folded in, they would be offered by every run for ever.
-->
{#snippet gaveUp(products: readonly string[], said: typeof COPY.generate.cannot)}
	{#each cannotIn(products) as row (row.key)}
		<!-- A sentence, so it wraps like one: only a fact (a count, a time) keeps to one line.
		     DRESSED BY: .sentence (the foot line holds every fact but this one to one line) -->
		{@const words = said(inSentence(row.label), row.cannot)}
		{@const lastBreak = words.lastIndexOf(' ')}
		<!-- The sentence's last word rides with the press, so a narrow line breaks inside the
		     sentence and never leaves the press alone under it. -->
		<span class="sentence">
			<span data-left-out={row.key}>
				<TasksLeftOut products={[row]} title={row.label}>
					{COPY.leftOut(row.cannot)}.
				</TasksLeftOut>
			</span>
			{words.slice(0, lastBreak + 1)}<span class="with-press">
				{words.slice(lastBreak + 1)}
				<Button
					tone="link"
					disabled={momentary(retrying !== null)}
					onclick={() => void retry(row.key)}
				>
					{retrying === row.key ? COPY.tryingAgain : COPY.tryAgain}
				</Button>
			</span>
		</span>
	{/each}
{/snippet}

{#if sheet?.measure_first}
	<!-- The note stands a group apart from the heading under it, as every block on a pane does. -->
	<div class="note-block">
		<Note tone="info">
			{#if sheet.measuring}
				{COPY.measuring}
			{:else}
				{COPY.notMeasured.said}
				<SettingLink section={COPY.notMeasured.section} setting={COPY.notMeasured.setting}>
					{COPY.notMeasured.link}
				</SettingLink>.
			{/if}
		</Note>
	</div>
{/if}

<SettingGroup id="tasks.stages" heading={TASKS.stages.heading} help={TASKS.stages.help}>
	{#each stages as task (task.id)}
		{#if task.id === 'scan'}
			<TaskWhen id="tasks.scan.when" task="scan" beside={scanEdit} more={scanFacts} />
		{:else if task.id === 'generate'}
			<TaskWhen
				id="tasks.generate.when"
				task="generate"
				beside={generateEdit}
				more={generateFacts}
			/>
		{:else if task.id === 'identify'}
			<TaskWhen
				id="tasks.identify.when"
				task="identify"
				beside={identifyEdit}
				more={identifyFacts}
			/>
		{/if}
		{@render rows?.(task)}
	{/each}
	<!-- A folder's own answers are set on Folders, from its menu; here, how many and a link. -->
	<ImportingFolders pointer />
</SettingGroup>

{@render after?.()}

<style>
	/* A count is a figure, in tabular figures so it does not jitter as it moves. */
	.count {
		font-variant-numeric: tabular-nums;
	}

	/* The last word of a sentence and the press after it, kept on one line. */
	.with-press {
		white-space: nowrap;
	}

	/* The note over the stages stands a group apart from the heading under it. */
	.note-block {
		margin-block-end: var(--space-6);
	}
</style>
