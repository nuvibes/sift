<script lang="ts">
	import { onMount, type Snippet } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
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
		activity?: Snippet;
	}

	let { activity }: Props = $props();

	const panel = new SettingsPanel();

	const SECTION = 'Scheduled tasks';

	const QUIET_KEYS = ['tasks.quiet_from', 'tasks.quiet_until', 'tasks.keep_awake'] as const;

	const section = $derived(panel.sections.find((one) => one.name === SECTION));
	const declared = $derived(section?.settings ?? []);

	const claimed = $derived(
		new Set<string>([
			...QUIET_KEYS,
			...taskList.tasks.flatMap((one) => [
				one.when_key,
				...(SET_ON[one.id] ? one.setting_keys : [])
			])
		])
	);
	const WHEN_KEY = /^tasks\.[^.]+\.when$/;
	const unclaimed = $derived(
		taskList.view === null
			? []
			: declared.filter((entry) => !claimed.has(entry.key) && !WHEN_KEY.test(entry.key))
	);

	const range = $derived.by(() => {
		const quiet = taskList.view?.quiet_hours;
		return quiet ? quietRange(quiet) : '';
	});

	function openQuiet(): void {
		drilldown.open(COPY.quiet.heading, quietPage, COPY.quiet.editShort);
	}
	$effect(() => drilldown.own(QUIET_KEYS, openQuiet));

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
				foot={quietNow || taskList.view?.awake_now ? quietState : undefined}
			>
				<div class="quiet-hours">
					<span class="range">{range}</span>
					<Button icon="edit" onclick={openQuiet} aria-label={COPY.quiet.edit}>
						{COPY.quiet.editShort}
					</Button>
				</div>
			</LabelledRow>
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
