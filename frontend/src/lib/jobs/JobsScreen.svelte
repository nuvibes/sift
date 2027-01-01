<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { replaceState } from '$app/navigation';
	import { page } from '$app/state';
	import Note from '$lib/components/common/Note.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Tabs from '$lib/components/common/Tabs.svelte';
	import { jobChanges, jobEnds, WalkingPace, whenChanged } from '$lib/library/changes.svelte';
	import { imports } from '$lib/library/imports.svelte';
	import { currentTurboMode } from '$lib/components/shell/turbo-mode';
	import Ledger from '$lib/settings-ui/Ledger.svelte';
	import Logs from '$lib/settings-ui/Logs.svelte';
	import ScheduledTasks from '$lib/settings-ui/ScheduledTasks.svelte';
	import { drilldown } from '$lib/settings-ui/drilldown.svelte';
	import AllPresses from './AllPresses.svelte';
	import type { Job } from './family';
	import { COPY } from './JobsScreen.search';
	import { Queue, type Which } from './queue.svelte';
	import { OWNED, addressOf, landingFor, type ActivityTab } from './tabs';
	import { tableOf } from './task-table';
	import { taskList } from './tasks.svelte';
	import TaskQueue from './TaskQueue.svelte';
	import TaskTable from './TaskTable.svelte';

	const landed = landingFor(
		typeof location === 'undefined' ? '' : location.search,
		typeof location === 'undefined' ? '' : location.hash
	);
	let tab = $state<ActivityTab>(landed.tab);
	let historyVerb = $state<string | undefined>(landed.verb);
	let historyDecisions = $state(landed.decisions ?? false);

	const TABS: { id: ActivityTab; label: string }[] = [
		{ id: 'tasks', label: COPY.tabs.tasks },
		{ id: 'history', label: COPY.tabs.history },
		{ id: 'log', label: COPY.tabs.log }
	];

	function choose(next: ActivityTab, verb?: string) {
		tab = next;
		historyVerb = next === 'history' ? verb : undefined;
		historyDecisions = false;
		if (next === 'tasks') void queue.refresh();
		if (typeof location === 'undefined') return;
		try {
			replaceState(addressOf(next), page.state);
		} catch {}
	}

	onMount(() => {
		const tasksTab = drilldown.ownSection('tasks', () => {
			if (tab !== 'tasks') [tab, historyVerb, historyDecisions] = ['tasks', undefined, false];
		});
		const released = Object.entries(OWNED).map(([key, landing]) =>
			drilldown.own([key], () => {
				const decisions = landing.decisions ?? false;
				if (tab !== landing.tab || historyVerb !== landing.verb || historyDecisions !== decisions) {
					tab = landing.tab;
					historyVerb = landing.verb;
					historyDecisions = decisions;
				}
			})
		);
		return () => {
			tasksTab();
			for (const release of released) release();
		};
	});

	const queue = new Queue();

	let now = $state(Math.floor(Date.now() / 1000));

	let compact = $state(false);

	const pace = new WalkingPace((ended) =>
		tab === 'tasks' ? Promise.all([queue.refresh(), ended && taskList.load()]) : undefined
	);
	whenChanged(jobEnds, () => pace.taken());
	whenChanged(jobChanges, pace);

	onMount(() => {
		if (tab === 'tasks') void queue.refresh();
		const clock = setInterval(() => (now = Math.floor(Date.now() / 1000)), 1000);
		const again = () => {
			if (tab === 'tasks' && document.visibilityState === 'visible') void queue.refresh();
		};
		window.addEventListener('focus', again);
		document.addEventListener('visibilitychange', again);
		return () => {
			clearInterval(clock);
			window.removeEventListener('focus', again);
			document.removeEventListener('visibilitychange', again);
		};
	});

	const eco = $derived(currentTurboMode(true));

	const groups = $derived(tableOf(imports.tasks ?? queue.page, taskList.tasks, now));

	const QUEUE_ID = 'tasks.queue';

	async function showFailed() {
		await queue.setFilter('failed');
		await tick();
		document.getElementById(QUEUE_ID)?.scrollIntoView({ block: 'start' });
	}

	function pauses({ id, type }: Job, paused: boolean): readonly Which[] {
		const every = groups.flatMap((one) => (one.id === 'other' ? one.rows : []));
		const own = every.find((row) => row.which.some((one) => one.type === type))?.which ?? [];
		if (own.length > 0 || !paused) return own;
		const passes = Object.entries((imports.tasks ?? queue.page)?.families ?? {});
		const [family] = passes.find(([, pass]) => pass.types.includes(type)) ?? [];
		if (family === 'scan') return [{ importing: true }];
		return [family ? { run: id } : { type }];
	}
</script>

<div class="activity-tabs">
	<Tabs
		tabs={TABS}
		current={tab}
		onselect={(id: string) => choose(id as ActivityTab)}
		controls="activity-tab"
		label={COPY.tabsLabel}
	/>
</div>

<div id="activity-tab" role="tabpanel" aria-label={TABS.find((one) => one.id === tab)?.label}>
	{#if tab === 'tasks'}
		<ScheduledTasks {activity} />
	{:else if tab === 'history'}
		{#key `${historyVerb}|${historyDecisions}`}
			<Ledger verb={historyVerb} decisions={historyDecisions} />
		{/key}
	{:else if tab === 'log'}
		<Logs />
	{/if}
</div>

{#snippet activity()}
	<Problem message={queue.problem} />
	<AllPresses {queue} {groups} onshowfailed={() => void showFailed()} />
	{#if eco !== null}
		<div class="stepping-back" data-live="sometimes"><Note>{COPY.steppingBack(eco)}</Note></div>
	{/if}
	{#if taskList.view}
		<TaskTable {queue} {groups} {now} {compact} onshowfailed={() => void showFailed()} />
	{/if}
	<TaskQueue {queue} {now} bind:compact {pauses} />
{/snippet}

<style>
	.activity-tabs {
		margin-block-end: var(--space-5);
	}

	.stepping-back {
		margin-block-end: var(--space-4);
	}
</style>
