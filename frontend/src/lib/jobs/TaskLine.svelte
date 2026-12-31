<script lang="ts" module>
	import { capital, type TaskRow } from './task-table';

	/** What a row's presses do; the page answers them. */
	export interface Acts {
		run: (row: TaskRow) => void;
		pause: (row: TaskRow, paused: boolean) => void;
		cancel: (row: TaskRow) => void;
		retry: (row: TaskRow) => void;
		showFailed: () => void;
	}
</script>

<script lang="ts">
	/* A task's row, and the parts of it under it. */
	import { Button, HistorySentence, MenuButton, SettingLink } from '$lib/components/common';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { pieceOf, thing, type ToastPiece } from '$lib/components/common/toast-pieces';
	import type { IconName } from '$lib/design/icons';
	import TasksLeftOut from '$lib/settings-ui/TasksLeftOut.svelte';
	import { COPY as WORDS } from '$lib/settings-ui/ScheduledTasks.search';
	import { COPY as IMPORTING } from '$lib/settings-ui/Importing.search';
	import { REGISTRY_HOME, labelFor } from '$lib/settings-ui/sections';
	import { exactly, sayAgo, sayWhen } from '$lib/shell/when';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import DryRun from './DryRun.svelte';
	import GridRow from './GridRow.svelte';
	import { COPY } from './JobsScreen.search';
	import { leftOut } from './left-out.svelte';
	import { lastRunSaid } from './standing';
	import TaskLine from './TaskLine.svelte';
	import TaskMenu from './TaskMenu.svelte';
	import { SET_ON, taskList } from './tasks.svelte';

	interface Props {
		row: TaskRow;
		acts: Acts;
		now: number;
		compact?: boolean;
		part?: boolean;
		/** Whether a row is open, where a person said; any other opens as it needs to. */
		said?: Readonly<Record<string, boolean>>;
		ontoggle?: (id: string, open: boolean) => void;
		/** The library folders a scan can't read now, each as the way to it. */
		outOfReach?: readonly ToastPiece[];
	}

	let {
		row,
		acts,
		now,
		compact = false,
		part = false,
		said = {},
		ontoggle,
		outOfReach = []
	}: Props = $props();

	const opened = $derived(!part && (said[row.id] ?? row.opens));
	const task = $derived(row.task);
	const setOn = $derived(task ? SET_ON[task.id] : undefined);
	const refused = $derived(Object.keys(row.refused));
	const files = $derived(leftOut.files(row.refused));
	/* Beside a state that counts files already, the number and the word alone, on its line. */
	const failures = $derived.by(() => {
		if (!row.unmade || !files) return '';
		return row.chip?.state === 'queued' ? COPY.someFailed(files) : COPY.filesFailed(files);
	});
	/* Where the switch that turned this task's feature off is drawn. */
	const offAt = $derived(
		task?.off ? { section: REGISTRY_HOME[task.off.section] ?? 'tasks', key: task.off.key } : null
	);
	/* A cell opens with a capital; on a phone the words follow "Last run:". */
	const ago = $derived.by(() => {
		const said = row.last ? sayAgo(row.last.ended_at, now) : '';
		return phoneWidth.yes ? said : capital(said);
	});
	const pressing = $derived(task !== null && taskList.pressing[task.id] !== undefined);
	const hasDots = $derived(row.run !== null || row.which.length > 0 || task !== null);

	/* A folder never scanned has no page yet, so it is its name alone. */
	const waitedFor = $derived(
		row.waitingFor.map(({ id, name }) => (id ? thing('folder', id, name) : { text: name }))
	);

	/* When it runs, with quiet hours' range where it waits for them, and its next run. */
	const whenSaid = $derived.by(() => {
		if (!task) return '';
		const next = task.next_run === null ? '' : ` ${WORDS.when.next(sayWhen(task.next_run, now))}.`;
		return `${COPY.whenLine}: ${taskList.whenLabel(task.when, row.when)}.${next}`;
	});
	const lastSaid = $derived(
		[`${COPY.lastLine}: ${lastRunSaid(row.last, now)}.`, row.last?.said].filter(Boolean).join(' ')
	);
</script>

{#snippet last()}
	{#if row.runs}
		<span class="phone-only">{COPY.lastLine}:</span>
		{#if row.last}
			<Tooltip label={exactly(row.last.ended_at)}>
				<span class:failed={row.last.outcome === 'failed'}>{ago}</span>
			</Tooltip>
		{:else}{COPY.never}{/if}
	{/if}
{/snippet}

{#snippet press(label: string, icon: IconName, onclick: () => void, disabled = false)}
	<Tooltip {label}>
		<Button tone="ghost" {icon} aria-label="{label}: {row.title}" {disabled} {onclick}>
			{label}
		</Button>
	</Tooltip>
{/snippet}

{#snippet needed()}
	{@render press(COPY.resume, 'play_arrow', () => acts.pause(row, false))}
{/snippet}

{#snippet presses()}
	{#if row.paused}
		{@render needed()}
	{:else if row.going}
		{@render press(COPY.pause, 'pause', () => acts.pause(row, true))}
	{:else if row.unmade && !row.ready}
		{@render press(COPY.tryAgain, 'sync', () => acts.retry(row))}
	{:else if row.run}
		{@render press(COPY.runNow, 'play_arrow', () => acts.run(row), pressing)}
	{/if}
	{#if row.cancels}{@render press(COPY.cancel, 'close', () => acts.cancel(row))}{/if}
{/snippet}

{#snippet dots()}
	{#if hasDots}
		<!-- A link to the task's When opens the menu it is in. -->
		<span data-setting-door={row.anchor ? '' : undefined}>
			<MenuButton label={COPY.more(row.title)}>
				<TaskMenu
					{row}
					onrun={() => acts.run(row)}
					onpause={() => acts.pause(row, !row.paused)}
					oncancel={() => acts.cancel(row)}
					onretry={() => acts.retry(row)}
				/>
			</MenuButton>
		</span>
	{/if}
{/snippet}

<!-- Why the row stands as it does, then when it runs and how it last ended. -->
{#snippet detail()}
	{#if offAt}
		<p>
			{WORDS.when.off}
			{WORDS.when.turnOn}
			<SettingLink section={offAt.section} setting={offAt.key}>
				{labelFor(offAt.section)}
			</SettingLink>.
		</p>
	{/if}
	{#each row.reasons as reason (reason)}<p>{reason}</p>{/each}
	{#each row.lacks as section (section)}
		<p>
			{COPY.models}
			<SettingLink {section} setting="{section}.download">{labelFor(section)}</SettingLink>.
		</p>
	{/each}
	{#if row.waitingFor.length > 0}
		<p><HistorySentence pieces={COPY.waitsFor(waitedFor).map(pieceOf)} /></p>
	{/if}
	{#if outOfReach.length > 0}
		<p><HistorySentence pieces={IMPORTING.scan.outOfReach(outOfReach).map(pieceOf)} /></p>
	{/if}
	{#if refused.length > 0}
		<p data-left-out={row.id}>
			{#if !row.unmade && files}{COPY.filesFailed(files)}.{/if}
			<TasksLeftOut products={leftOut.named(refused)} title={row.title}>
				{COPY.seeEach}
			</TasksLeftOut>
		</p>
	{/if}
	{#if row.failedRuns > 0}
		<p>
			{COPY.list.failed(row.failedRuns)}
			<Button tone="link" onclick={acts.showFailed}>{COPY.list.showFailed}</Button>
		</p>
	{/if}
	{#if task}<p>{whenSaid}</p>{/if}
	{#if setOn}
		<p>
			{WORDS.when.setOn}
			<SettingLink section={setOn.section} setting={setOn.setting}>
				{labelFor(setOn.section)}
			</SettingLink>.
		</p>
	{/if}
	<p>{lastSaid}</p>
	{#if task && (task.dry_running || task.dry_run)}<DryRun {task} {now} />{/if}
{/snippet}

{#snippet parts()}
	{#each row.parts as one (one.id)}<TaskLine row={one} {acts} {now} part />{/each}
{/snippet}

<GridRow
	id={row.anchor}
	title={row.title}
	help={row.help}
	chip={row.chip}
	beside={failures}
	count={row.count}
	left={row.left}
	{last}
	ran={row.runs}
	when={row.when}
	{part}
	{compact}
	{opened}
	ontoggle={part ? undefined : () => ontoggle?.(row.id, !opened)}
	presses={part ? undefined : presses}
	needed={!part && row.paused ? needed : undefined}
	{dots}
	{detail}
	rows={parts}
/>

<style>
	p {
		margin: 0;
		max-inline-size: var(--reading-measure);
		overflow-wrap: anywhere;
	}

	.failed {
		color: var(--sift-bad-text);
	}

	/* The column's heading says it everywhere but on a phone, where the rows are stacked. */
	.phone-only {
		display: none;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.phone-only {
			display: inline;
		}
	}
</style>
