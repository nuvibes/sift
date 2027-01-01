<script lang="ts">
	import { onMount } from 'svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import { place, type ToastPiece } from '$lib/components/common/toast-pieces';
	import { foldersOutOfReach, retryBuild } from '$lib/library/importing';
	import { jobChanges, WalkingPace, whenChanged } from '$lib/library/changes.svelte';
	import { drilldown } from '$lib/settings-ui/drilldown.svelte';
	import { resolveAddress, settingsPath } from '$lib/settings-ui/sections';
	import { refusalOf } from '$lib/settings-ui/settings';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { COPY } from './JobsScreen.search';
	import { leftOut } from './left-out.svelte';
	import type { Queue } from './queue.svelte';
	import { sayCanceled } from './row-words';
	import TaskGrid from './TaskGrid.svelte';
	import TaskLine, { type Acts } from './TaskLine.svelte';
	import type { TaskGroup, TaskRow } from './task-table';
	import { pressTask, taskList } from './tasks.svelte';

	interface Props {
		queue: Queue;
		groups: readonly TaskGroup[];
		now: number;
		compact?: boolean;
		onshowfailed: () => void;
	}

	let { queue, groups, now, compact = false, onshowfailed }: Props = $props();

	let said = $state<Record<string, boolean>>({});

	$effect(() => {
		const released = groups.flatMap((group) =>
			group.rows.flatMap((row) => {
				const anchors = row.parts.flatMap((one) => one.anchor ?? []);
				if (anchors.length === 0) return [];
				return [drilldown.own(anchors, () => (said = { ...said, [row.id]: true }))];
			})
		);
		return () => released.forEach((release) => release());
	});

	let outOfReach = $state<ToastPiece[]>([]);
	const FOLDERS = settingsPath(resolveAddress('library'));
	async function readFolders(): Promise<void> {
		try {
			outOfReach = (await foldersOutOfReach()).map((folder) => place(folder.name, FOLDERS));
		} catch {}
	}
	onMount(() => void readFolders());
	whenChanged(jobChanges, new WalkingPace(readFolders));

	const anyRefused = $derived(
		groups.some((one) => one.rows.some((row) => Object.keys(row.refused).length > 0))
	);
	$effect(() => {
		if (anyRefused) void leftOut.read();
	});

	$effect(() => {
		for (const row of groups.flatMap((one) => one.rows))
			for (const one of [row, ...row.parts]) if (one.unmade) void leftOut.count(one.refused);
	});

	async function run(row: TaskRow): Promise<void> {
		if (!row.run) return;
		const only = row.run.parts ? { parts: row.run.parts } : {};
		await pressTask(row.run.task, 'now', only, row.title);
		void queue.refresh();
	}

	async function pause(row: TaskRow, paused: boolean): Promise<void> {
		try {
			await queue.pause(row.which, paused);
			await taskList.load();
		} catch (error) {
			toasts.show(paused ? COPY.cannotPause(row.title) : COPY.cannotResume(row.title), {
				tone: 'error',
				failure: error
			});
		}
	}

	async function retry(row: TaskRow): Promise<void> {
		try {
			await retryBuild(Object.keys(row.refused));
			await queue.refresh();
			void leftOut.read();
		} catch (error) {
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		}
	}

	let canceling = $state<TaskRow | null>(null);
	let asking = $state(false);

	async function cancel(): Promise<void> {
		const row = canceling;
		if (!row) return;
		try {
			sayCanceled(await queue.cancelWork(row.which), row.title);
		} catch (error) {
			toasts.show(COPY.cannotCancel(row.title), { tone: 'error', failure: error });
		}
	}

	const acts: Acts = {
		run: (row) => void run(row),
		pause: (row, paused) => void pause(row, paused),
		retry: (row) => void retry(row),
		cancel: (row) => ([canceling, asking] = [row, true]),
		showFailed: () => onshowfailed()
	};
</script>

<TaskGrid label={COPY.table} heads>
	{#each groups as group (group.id)}
		<div class="group" role="row">
			<div role="cell">
				{#if group.id === 'import'}
					<SectionHeading id="tasks.stages" ruled={false}>{COPY.groups.import}</SectionHeading>
				{:else}
					<SectionHeading id="tasks.others" ruled={false}>{COPY.groups.other}</SectionHeading>
				{/if}
			</div>
		</div>
		{#each group.rows as row (row.id)}
			<TaskLine
				{row}
				{acts}
				{now}
				{compact}
				{said}
				ontoggle={(id, open) => (said = { ...said, [id]: open })}
				outOfReach={row.id === 'scan' ? outOfReach : []}
			/>
		{/each}
	{/each}
</TaskGrid>

<ConfirmDialog
	bind:open={asking}
	title={canceling ? COPY.cancelPass(canceling.title) : ''}
	consequence={COPY.cancelPassSays}
	confirmLabel="Cancel task"
	cancelLabel="Keep running"
	destructive={false}
	onconfirm={() => void cancel()}
/>

<style>
	.group {
		grid-column: 1 / -1;
		padding-block-start: var(--space-6);
		border-block-start: 1px solid var(--sift-line);
	}

	:global(.heads) + .group {
		padding-block-start: var(--space-3);
	}
</style>
