<script lang="ts">
	/* When a task runs, on the pane that owns it, and what it last did and does next. */
	import { faultOr } from '$lib/api/fault';
	import { onMount, type Snippet } from 'svelte';
	import {
		Badge,
		LabelledRow,
		Select,
		SettingLink,
		Tooltip,
		type SelectOption
	} from '$lib/components/common';
	import Unread from './Unread.svelte';
	import { refusalOf } from '$lib/settings-ui/settings';
	import { taskList, type TaskView } from '$lib/jobs/tasks.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { exactly, sayAgo, sayWhen } from '$lib/shell/when';
	import { doneOf, inEcoMode, nowState, takesSaid } from '$lib/jobs/family';
	import { standingOf, type RowOfTask } from '$lib/jobs/rows-of-task';
	import { endSaid, stateOf } from '$lib/jobs/standing';
	import { imports } from '$lib/library/imports.svelte';
	import { sayDuration } from '$lib/shell/duration';
	import { COPY } from './ScheduledTasks.search';
	import { REGISTRY_HOME, labelFor } from './sections';

	interface Props {
		/** The task's id, as `/api/tasks` names it: `scan`, `faces`, `smart-search`, `backup`. */
		task: string;
		/** What the row is called. The task's own title when absent; an owning pane may say "When it
		 *  runs", since the pane's heading already names the thing. */
		label?: string;
		/** The sentence under it. The task's own line when absent; an empty string draws none. */
		help?: string;
		/** Facts the owning pane adds to the foot, after the task's own. */
		more?: Snippet;
	}

	let { task, label, help, more }: Props = $props();

	const row = $derived<TaskView | undefined>(taskList.row(task));

	/* The moment every fact on the row is read against, kept half a minute fresh. */
	let now = $state(Math.floor(Date.now() / 1000));

	onMount(() => {
		void taskList.ensure();
		const tick = setInterval(() => (now = Math.floor(Date.now() / 1000)), 30_000);
		return () => clearInterval(tick);
	});

	async function choose(value: string): Promise<void> {
		try {
			await taskList.setWhen(task, value);
		} catch (error) {
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		}
	}

	/** How the last run ended, in words, with the moment. Null when none is on record. */
	function lastSaid(one: TaskView): string | null {
		if (!one.last) return null;
		const took = one.last.seconds;
		return COPY.when.last[one.last.outcome](
			sayAgo(one.last.ended_at, now),
			took === null || took === undefined ? null : sayDuration(took)
		);
	}

	/** Each answer explained in the menu, by the server's value for it. */
	const WHEN_NOTES: Readonly<Record<string, string>> = COPY.when.notes;

	/* The answers offered, each in the words `whenLabel` gives it, and the current one where it is
	   none of them: a stage whose tasks disagree reads Mixed, which is drawn and cannot be chosen. */
	const said = (one: { value: string; label: string }): SelectOption => ({
		value: one.value,
		label: taskList.whenLabel(one.value, one.label),
		note: WHEN_NOTES[one.value]
	});
	const options = $derived.by((): SelectOption[] => {
		if (!row) return [];
		const answers = row.whens.map(said);
		if (row.whens.some((one) => one.value === row.when)) return answers;
		return [{ value: row.when, label: COPY.when.mixed, disabled: true }, ...answers];
	});

	/* Where the switch that turned this task's feature off is drawn: the pane its section maps to. */
	const offAt = $derived(
		row?.off ? { section: REGISTRY_HOME[row.off.section] ?? 'tasks', key: row.off.key } : null
	);

	/* How it stands: its rows on Activity, off the page those are drawn from, each in the words
	   they are drawn in; or, for upkeep with no row there, its own. */
	$effect(() => imports.drawsTasks().done);
	const lines = $derived<RowOfTask[]>(row ? standingOf(row, imports.tasks) : []);
	const working = $derived(lines.some((one) => one.record.state === 'working'));
	const eco = $derived(inEcoMode(imports.tasks));

	/** How much of a line's work is done, while there is some to do now: files as its row counts
	 * them, else what is queued. */
	function countSaid({ pass, key, record }: RowOfTask): string | null {
		if (record.state === 'idle' || record.state === 'off' || record.state === 'cannot_run')
			return null;
		if (pass) return doneOf(key, record);
		const queued = row?.unit === 'file' ? record.left.queued : record.waiting;
		// One run queued is what its chip says already.
		if (queued === 0 || (queued === 1 && row?.unit !== 'file' && record.state === 'due'))
			return null;
		return COPY.when.waiting(queued, (queued === 1 ? row?.unit : row?.units) ?? '');
	}

	/** When it ends, why nothing can say, or what a run of it would take. */
	function timeSaid({ record }: RowOfTask): string | null {
		if (record.problem) return record.problem;
		return endSaid(record.ends, eco) || takesSaid(record, eco);
	}

	function factOf({ state, held }: RowOfTask['record']): string {
		if (held?.by === 'paused') return 'paused';
		return state === 'working' ? 'running' : 'state';
	}

	/** The count and the time as one phrase: a range follows the count, a sentence stands after it. */
	function workSaid(one: RowOfTask): string {
		const [count, time] = [countSaid(one), timeSaid(one)];
		if (!count || !time) return count ?? time ?? '';
		return /^[A-Z]/.test(time) ? `${count}. ${time}` : `${count}, ${time}`;
	}
</script>

<!-- The state's chip, as the row on Activity wears it, and what there is to do. -->
{#snippet standing(line: RowOfTask)}
	{@const state = stateOf(line.record, now, line.pass)}
	{@const work = workSaid(line)}
	<span data-fact={factOf(line.record)}>
		<Badge state={nowState(state.tone)} label={state.word} wraps />
	</span>
	{#if work}<span class="sentence work" data-fact="work">{work}</span>{/if}
{/snippet}

{#snippet facts()}
	{#if row}
		<p class="facts" data-live>
			{#if offAt}
				<span class="off">
					{COPY.when.off}
					{COPY.when.turnOn}
					<SettingLink section={offAt.section} setting={offAt.key}>
						{labelFor(offAt.section)}
					</SettingLink>.
				</span>
			{/if}
			{#if !offAt && lines.length === 1}
				{@render standing(lines[0])}
			{/if}
			{#if row.last && !working}
				{@const said = lastSaid(row)}
				<Tooltip
					label={row.last.said
						? COPY.when.said(exactly(row.last.ended_at), row.last.said)
						: exactly(row.last.ended_at)}
				>
					<span class:failed={row.last.outcome === 'failed'}>{said}</span>
				</Tooltip>
			{/if}
			{#if row.next_run !== null && lines[0]?.record.later?.at !== row.next_run}
				<Tooltip label={exactly(row.next_run)}>
					<span>{COPY.when.next(sayWhen(row.next_run, now))}</span>
				</Tooltip>
			{/if}
			{@render more?.()}
		</p>
	{:else if taskList.failed}
		<p class="facts">{faultOr(taskList.failure, COPY.when.cannotLoad)}</p>
	{:else}
		<!-- The task is being read: the line it says under itself keeps its room. -->
		<p class="facts"><Unread of="line" /></p>
	{/if}
{/snippet}

<LabelledRow
	id={`tasks.${task}.when`}
	label={label ?? row?.title ?? ''}
	help={help === undefined ? row?.when_help || row?.explain : help || undefined}
	wide
	besideField
	foot={facts}
>
	<div class="when" data-task={task}>
		{#if row}
			<div class="choice">
				<Select
					value={row.when}
					{options}
					label={COPY.when.choose(row.title)}
					sizeTo={taskList.tasks.flatMap((one) =>
						one.whens.map((when) => taskList.whenLabel(when.value, when.label))
					)}
					onValueChange={(value) => void choose(value)}
				/>
			</div>
		{:else if !taskList.failed}
			<!-- And so does its choice, so the rows under it stay where they are. -->
			<Unread />
		{/if}
	</div>
</LabelledRow>

<style>
	/* The choice and its press on one line, ending at the column's far edge like every control
	   on the pane. */
	.when {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
		inline-size: 100%;
	}

	/* As wide as its widest answer, like every select; packed to the column's end beside its press. */
	.choice {
		flex: 0 1 auto;
		min-inline-size: 0;
	}

	/* The facts, read left to right under the help: each one a phrase, the line wrapping between
	   them and never inside one. */
	.facts {
		display: flex;
		flex-wrap: wrap;
		column-gap: var(--space-4);
		row-gap: var(--space-1);
		margin: 0;
	}

	.work {
		font-variant-numeric: tabular-nums;
	}

	/* The sentence for a feature that is off: the whole foot line, so its link is not read as a fact. */
	.off {
		flex-basis: 100%;
	}

	/* A fact that is a sentence (why a feature is off, what a stage still has to do) carries the
	   `sentence` class and wraps like one; the rest are short phrases. */
	.facts > :global(*:not(.sentence)) {
		white-space: nowrap;
	}

	/* A run that failed is the one fact on the row somebody has to do something about. */
	.failed {
		color: var(--sift-bad-text);
	}
</style>
