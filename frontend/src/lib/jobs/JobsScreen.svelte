<script lang="ts">
	import { onMount, tick } from 'svelte';
	import { replaceState } from '$app/navigation';
	import { page } from '$app/state';
	import { Note, Problem, Tabs } from '$lib/components/common';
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

	/* Settings > Tasks and Activity: when each task runs, what Sift is doing, what happened and
	 * what the program wrote down. */
	const landed = landingFor(
		typeof location === 'undefined' ? '' : location.search,
		typeof location === 'undefined' ? '' : location.hash
	);
	let tab = $state<ActivityTab>(landed.tab);
	/* The act History opens filtered to, where a door asked for one. */
	let historyVerb = $state<string | undefined>(landed.verb);
	/* And whether it opens on the decisions alone, keyed the same way. */
	let historyDecisions = $state(landed.decisions ?? false);

	const TABS: { id: ActivityTab; label: string }[] = [
		{ id: 'tasks', label: COPY.tabs.tasks },
		{ id: 'history', label: COPY.tabs.history },
		{ id: 'log', label: COPY.tabs.log }
	];

	/** Show a tab, and put its address in the bar so a refresh or a copied link comes back to it. */
	function choose(next: ActivityTab, verb?: string) {
		tab = next;
		historyVerb = next === 'history' ? verb : undefined;
		historyDecisions = false;
		if (next === 'tasks') void queue.refresh(); // read only while its tab shows
		if (typeof location === 'undefined') return;
		try {
			replaceState(addressOf(next), page.state);
		} catch {
			// Before the router has started, or in a test without one: the tab still changes.
		}
	}

	/* EVERY KEY DRAWN ON A TAB IS OWNED BY THAT TAB, through the frame's own mechanism: a deep
	   link asks the key's owner to open its place before it hunts for the row (`revealSetting`). */
	onMount(() => {
		/* Tasks draws a row per task, from the server, so no table lists them: a key on this
		   section no other tab owns is a Tasks row, and a link to one opens Tasks first. */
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

	// The clock the ages are measured against.
	let now = $state(Math.floor(Date.now() / 1000));

	let compact = $state(false);

	/* Read when its tab opens, and again when the connection says the queue moved while it shows,
	   at a walking pace; a task's end is past that pace, as its row then says what it did. */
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

	/* From the rail's own read, so a press there answers here immediately too. Activity is an admin's. */
	const eco = $derived(currentTurboMode(true));

	/* THE TABLE AND THE QUEUE ARE ONE PAGE'S READING: the newest answer to a read of the queue,
	   whoever asked, beside each task's own record. */
	const groups = $derived(tableOf(imports.tasks ?? queue.page, taskList.tasks, now));

	const QUEUE_ID = 'tasks.queue';

	/** The failed ones in the queue, brought into view: where a failed run's row says why. */
	async function showFailed() {
		// After the failed page has landed and drawn: scrolled while the list is still a skeleton,
		// the list grows under the reader and the rows they were sent to are off the screen.
		await queue.setFilter('failed');
		await tick();
		document.getElementById(QUEUE_ID)?.scrollIntoView({ block: 'start' });
	}

	/* What a pause of a run names: the task whose work its type is, where one run is all of it. A
	   pass's run is one of many, so it has no pause of its own, and once paused it goes on by its own
	   id, for what it makes: Fingerprint pressed alone is a run of Generate's type. An import goes on
	   with the pictures of its files; a run of no row, by its own type. */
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

<!-- The three tabs. Above everything, because they decide what everything under them is. -->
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

<!-- What Sift does over the library and what it is doing now, between the pane's own rows. -->
{#snippet activity()}
	<Problem message={queue.problem} />
	<AllPresses {queue} {groups} onshowfailed={() => void showFailed()} />
	<!-- In eco mode or turbo mode: the sidebar leaf's words. -->
	{#if eco !== null}
		<div class="stepping-back" data-live="sometimes"><Note>{COPY.steppingBack(eco)}</Note></div>
	{/if}
	{#if taskList.view}
		<TaskTable {queue} {groups} {now} {compact} onshowfailed={() => void showFailed()} />
	{/if}
	<TaskQueue {queue} {now} bind:compact {pauses} />
{/snippet}

<style>
	/* The four tabs sit apart from the Activity tab's own strip under them, which narrows one list. */
	.activity-tabs {
		margin-block-end: var(--space-5);
	}

	.stepping-back {
		margin-block-end: var(--space-4);
	}
</style>
