<script lang="ts">
	/* Settings > Tasks and Activity > Tasks: WHEN every piece of work Sift does over the library
	 * runs. */
	import { onMount, type Snippet } from 'svelte';
	import { Button, LabelledRow, Problem, Skeleton } from '$lib/components/common';
	import { quietRange, SET_ON, taskList } from '$lib/jobs/tasks.svelte';
	import { clockHour } from '$lib/shell/when';
	import Importing from './Importing.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import ImportingFolders from './ImportingFolders.svelte';
	import { drilldown } from './drilldown.svelte';
	import { SettingsPanel } from './panel.svelte';
	import { COPY } from './ScheduledTasks.search';

	interface Props {
		/** The table of tasks and the queue, which Tasks and Activity hands in. */
		activity?: Snippet;
	}

	let { activity }: Props = $props();

	const panel = new SettingsPanel();

	/* The settings section this pane is the screen for. Every entry in it is drawn below. */
	const SECTION = 'Scheduled tasks';

	/* Quiet hours' three rows, in reading order, on a page of their own; each is still an ordinary
	   registry row. */
	const QUIET_KEYS = ['tasks.quiet_from', 'tasks.quiet_until', 'tasks.keep_awake'] as const;

	const section = $derived(panel.sections.find((one) => one.name === SECTION));
	const declared = $derived(section?.settings ?? []);

	/* What is drawn elsewhere: a task's When is on its row, and the settings of one another pane
	   schedules are on that pane. */
	const claimed = $derived(
		new Set<string>([
			...QUIET_KEYS,
			...taskList.tasks.flatMap((one) => [
				one.when_key,
				...(SET_ON[one.id] ? one.setting_keys : [])
			])
		])
	);
	/* A When (`tasks.<id>.when`, the one shape the server gives every task's When) is its row's
	   to draw. */
	const WHEN_KEY = /^tasks\.[^.]+\.when$/;
	const unclaimed = $derived(
		taskList.view === null
			? []
			: declared.filter((entry) => !claimed.has(entry.key) && !WHEN_KEY.test(entry.key))
	);

	/* The range as a person reads it: "11 PM to 7 AM", the words every "During quiet hours" on a
	   task row carries after it (`quietRange`), so the row and the choices never say it two ways. */
	const range = $derived.by(() => {
		const quiet = taskList.view?.quiet_hours;
		return quiet ? quietRange(quiet) : '';
	});

	/* The two times and the keep-awake switch are the quiet-hours row's own page. */
	function openQuiet(): void {
		drilldown.open(COPY.quiet.heading, quietPage, COPY.quiet.editShort);
	}
	$effect(() => drilldown.own(QUIET_KEYS, openQuiet));

	/* Where quiet hours stand this moment, in one sentence; while they are not on, the range in
	   the row already says when they start, so nothing is said twice. */
	const quietNow = $derived.by(() => {
		const quiet = taskList.view?.quiet_hours;
		if (!quiet?.open) return null;
		if (quiet.closes_at === null) return COPY.quiet.allDay;
		return COPY.quiet.openNow(clockHour(quiet.ends));
	});

	onMount(() => {
		void taskList.ensure();
		void panel.load();
	});
</script>

{#snippet quietState()}
	<span data-live="sometimes">
		{quietNow ?? ''}
		{#if taskList.view?.awake_now}{COPY.quiet.awakeNow}{/if}
	</span>
{/snippet}

<!-- The quiet-hours row's page: the two times and whether the device is kept awake for them. -->
{#snippet quietPage()}
	<SettingGroup>
		{#each panel.pick(...QUIET_KEYS) as entry (entry.key)}
			<SettingRow
				{entry}
				value={panel.value(entry.key)}
				onchange={(next: unknown) => panel.save(entry.key, next)}
			/>
		{/each}
	</SettingGroup>
{/snippet}

<section>
	<p class="lede">{COPY.lede}</p>

	{#if taskList.view === null && !taskList.failed}
		<Skeleton lines={4} />
	{:else if taskList.failed}
		<!-- Deliberately not "nothing is scheduled". A request that failed says nothing about what
		     runs, and the reassuring reading of silence here is the wrong one. -->
		<Problem failure={taskList.failure} message={COPY.cannotLoad} />
	{:else}
		<Importing />
	{/if}

	{@render activity?.()}

	<div class="foot">
		<SettingGroup>
			<LabelledRow
				id="tasks.quiet-hours"
				label={COPY.quiet.heading}
				help={COPY.quiet.help}
				disclosure={COPY.quiet.more}
				foot={quietNow || taskList.view?.awake_now ? quietState : undefined}
			>
				<div class="quiet-hours">
					<span class="range">{range}</span>
					<Button icon="edit" onclick={openQuiet} aria-label={COPY.quiet.edit}>
						{COPY.quiet.editShort}
					</Button>
				</div>
			</LabelledRow>
			<!-- A folder's own answers are set on Folders, from its menu; here, how many and a link. -->
			<ImportingFolders pointer />
		</SettingGroup>
	</div>

	{#if unclaimed.length > 0}
		<SettingGroup heading={COPY.other.name} help={COPY.other.help}>
			{#each unclaimed as entry (entry.key)}
				<SettingRow
					{entry}
					value={panel.value(entry.key)}
					onchange={(next: unknown) => panel.save(entry.key, next)}
				/>
			{/each}
		</SettingGroup>
	{/if}
</section>

<style>
	.foot {
		margin-block-start: var(--space-8);
	}

	.lede {
		margin: 0 0 var(--space-4);
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	/* The range as the row's value, and its Edit, ending at the column's far edge. */
	.quiet-hours {
		display: flex;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-3);
		inline-size: 100%;
	}

	.range {
		font: var(--text-body);
		color: var(--sift-ink-2);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}
</style>
