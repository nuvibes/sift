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
	import { standingOf, type RowOfTask } from '$lib/jobs/rows-of-task';
	import { imports } from '$lib/library/imports.svelte';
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
	/* Each product's name, and whether the benchmark has run. */
	let sheet = $state<Sheet | null>(null);
	/* The library folders a scan can't read now, each by name and a way to Folders. */
	let outOfReach = $state<ToastPiece[]>([]);
	const FOLDERS = settingsPath(resolveAddress('library'));
	let retrying = $state<string | null>(null);
	let generation = 0;
	onMount(() => {
		void load();
		void taskList.ensure();
	});

	/* As work moves, the folders out of reach may answer again. */
	whenChanged(jobChanges, new WalkingPace(load));

	/* And again when a setting moves somewhere else: this account in a browser, a second window,
	 * or another admin changing one the installation shares. */
	whenChanged(settingChanges, () => void load());

	async function load() {
		const mine = generation;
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

	/* The rows of Activity a stage is, off the page those are drawn from. */
	function rowsOfStage(stage: string): RowOfTask[] {
		const task = taskList.row(stage);
		return task ? standingOf(task, imports.tasks) : [];
	}

	/** The products in a stage a run has given up on, with how many files each. */
	function cannotIn(products: readonly string[], stage: string): (BuildRow & { failed: number })[] {
		const refused: Record<string, number> = {};
		for (const { record } of rowsOfStage(stage)) Object.assign(refused, record.refused);
		return rowsOf(products)
			.map((row) => ({ ...row, failed: refused[row.key] ?? 0 }))
			.filter((row) => row.failed > 0);
	}

	/** Forget what a product gave up on, so its files are offered again. Queues nothing. */
	async function retry(key: string) {
		if (retrying) return;
		retrying = key;
		try {
			await retryBuild([key]);
			// The count of them is the task's, and nothing is queued that would ring for it.
			await imports.refresh(false);
			void leftOut.read();
		} catch (error) {
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		} finally {
			retrying = null;
		}
	}

	/* The folders a scan can't read now, after what the Scan row says of the rest. */
	const scanNote = $derived(outOfReach.length > 0 ? COPY.scan.outOfReach(outOfReach) : null);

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

<!-- What stands under a stage's facts: a folder out of reach, and the files it gave up on. -->
{#snippet scanFacts()}
	{#if scanNote}
		<span class="sentence" data-count="scan">
			<HistorySentence pieces={scanNote.map(pieceOf)} />
		</span>
	{/if}
{/snippet}
{#snippet generateFacts()}
	{@render gaveUp(cannotIn(GENERATE_PRODUCTS, 'generate'), COPY.generate.cannot)}
{/snippet}
{#snippet identifyFacts()}
	{@render gaveUp(cannotIn(IDENTIFY_PRODUCTS, 'identify'), COPY.identify.cannot)}
{/snippet}

<!--
	The files a product gave up on (one that will not decode, one with no frame to cut) are their own
	line, never folded into the count: folded in, they would be offered by every run for ever.
-->
{#snippet gaveUp(rows: ReturnType<typeof cannotIn>, said: typeof COPY.generate.cannot)}
	{#each rows as row (row.key)}
		<!-- A sentence, so it wraps like one: only a fact (a count, a time) keeps to one line.
		     DRESSED BY: .sentence (the foot line holds every fact but this one to one line) -->
		{@const words = said(inSentence(row.label), row.failed)}
		{@const lastBreak = words.lastIndexOf(' ')}
		<!-- The sentence's last word rides with the press, so a narrow line breaks inside the
		     sentence and never leaves the press alone under it. -->
		<span class="sentence">
			<span data-left-out={row.key}>
				<TasksLeftOut products={[row]} title={row.label}>
					{COPY.leftOut(row.failed)}.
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
	/* The last word of a sentence and the press after it, kept on one line. */
	.with-press {
		white-space: nowrap;
	}

	/* The note over the stages stands a group apart from the heading under it. */
	.note-block {
		margin-block-end: var(--space-6);
	}
</style>
