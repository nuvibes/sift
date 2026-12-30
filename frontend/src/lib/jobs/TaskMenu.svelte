<script lang="ts">
	/* Everything a task's row can do, behind its dots: its presses, when it runs, part of it, its
	 * dry run and its settings. */
	import { ContextMenuGroup, ContextMenuItem } from '$lib/components/common';
	import NarrowBox from '$lib/components/common/NarrowBox.svelte';
	import { COPY as WORDS } from '$lib/settings-ui/ScheduledTasks.search';
	import { drilldown } from '$lib/settings-ui/drilldown.svelte';
	import { resolveAddress, settingsPath } from '$lib/settings-ui/sections';
	import { refusalOf } from '$lib/settings-ui/settings';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { GREYED } from '$lib/tips/greyed';
	import { COPY } from './JobsScreen.search';
	import type { TaskRow } from './task-table';
	import { pressTask, SET_ON, taskList, type Only } from './tasks.svelte';

	interface Props {
		row: TaskRow;
		onrun: () => void;
		onpause: () => void;
		oncancel: () => void;
		onretry: () => void;
	}

	let { row, onrun, onpause, oncancel, onretry }: Props = $props();

	const task = $derived(row.task);
	const setOn = $derived(task ? SET_ON[task.id] : undefined);

	/** Each answer explained in the menu, by the server's value for it. */
	const NOTES: Readonly<Record<string, string>> = WORDS.when.notes;

	async function choose(value: string): Promise<void> {
		if (!task) return;
		try {
			await taskList.setWhen(task.id, value);
		} catch (error) {
			toasts.show(refusalOf(error), { tone: 'error', failure: error });
		}
	}

	/* What is ticked: some of the task's parts, some library folders. */
	let ticked = $state<string[]>([]);
	let tickedFolders = $state<string[]>([]);
	const folders = $derived(task?.locations ? (taskList.view?.folders ?? []) : []);
	const choices = $derived((task?.parts.length ?? 0) > 0 || folders.length > 0);
	const anyTicked = $derived(ticked.length > 0 || tickedFolders.length > 0);

	/* What is typed in the box, and the parts and folders it leaves. */
	let narrowed = $state('');
	const needle = $derived(narrowed.trim().toLocaleLowerCase());
	const matching = <T extends { label: string }>(list: readonly T[]): T[] =>
		needle ? list.filter((one) => one.label.toLocaleLowerCase().includes(needle)) : [...list];
	const shownParts = $derived(matching(task?.parts ?? []));
	const shownFolders = $derived(matching(folders));

	/* Keys the menu walks its rows with pass through the box; every other key is typing, which
	   the menu's own type-to-find would otherwise take as a jump to a row. */
	const WALKS = new Set(['ArrowDown', 'ArrowUp', 'Escape', 'Tab']);
	function typing(event: KeyboardEvent): void {
		if (!WALKS.has(event.key)) event.stopPropagation();
	}

	const flip = (list: string[], key: string): string[] =>
		list.includes(key) ? list.filter((one) => one !== key) : [...list, key];

	/* The ticked part, as the run route takes it: an untouched group is all of it. */
	const only = (): Only => ({
		...(ticked.length ? { parts: ticked } : {}),
		...(tickedFolders.length ? { locations: tickedFolders } : {})
	});

	/* A stage's settings are on a page of their own. */
	const editable = $derived(['scan', 'generate', 'identify'].includes(row.id));
</script>

<ContextMenuGroup>
	{#if row.run}
		<ContextMenuItem label={COPY.runNow} icon="play_arrow" onselect={onrun} />
	{/if}
	{#if row.chip?.state === 'failed' && Object.keys(row.refused).length > 0}
		<ContextMenuItem label={COPY.tryAgain} icon="sync" onselect={onretry} />
	{/if}
	{#if row.which.length > 0}
		<ContextMenuItem
			label={row.paused ? COPY.resume : COPY.pause}
			icon={row.paused ? 'play_arrow' : 'pause'}
			disabled={!row.going && !row.paused}
			why={row.going || row.paused ? '' : GREYED.taskAtRest}
			onselect={onpause}
		/>
		<ContextMenuItem
			label={COPY.cancel}
			icon="close"
			disabled={!row.cancels}
			why={row.cancels ? '' : GREYED.taskAtRest}
			onselect={oncancel}
		/>
	{/if}
</ContextMenuGroup>
{#if task}
	<ContextMenuGroup>
		{#if setOn}
			<ContextMenuItem
				label={WORDS.when.whenHeading}
				icon="schedule"
				href={settingsPath(resolveAddress(setOn.section, setOn.setting))}
			/>
		{:else}
			<ContextMenuItem label={WORDS.when.whenHeading} icon="schedule">
				{#each task.whens as one (one.value)}
					<ContextMenuItem
						label={taskList.whenLabel(one.value, one.label)}
						note={NOTES[one.value]}
						checked={one.value === task.when}
						oneOf
						onselect={() => void choose(one.value)}
					/>
				{/each}
			</ContextMenuItem>
		{/if}
		{#if row.run && !row.run.parts}
			{#if choices}
				<ContextMenuItem label={WORDS.when.parts} icon="checklist">
					<ContextMenuGroup>
						<ContextMenuItem
							label={WORDS.when.runTicked}
							icon="play_arrow"
							disabled={!anyTicked}
							why={anyTicked ? '' : GREYED.nothingTicked}
							onselect={() => void pressTask(task.id, 'now', only())}
						/>
						{#if task.dry}
							<ContextMenuItem
								label={WORDS.when.dryRunTicked}
								icon="checklist"
								disabled={!anyTicked}
								why={anyTicked ? '' : GREYED.nothingTicked}
								onselect={() => void pressTask(task.id, 'now', { ...only(), dry: true })}
							/>
						{/if}
					</ContextMenuGroup>
					<div class="narrowing">
						<NarrowBox
							bind:value={narrowed}
							label={WORDS.when.narrow(task.title)}
							inset="row"
							onkeydown={typing}
						/>
					</div>
					{#if shownParts.length === 0 && shownFolders.length === 0}
						<p class="unmatched">{WORDS.when.nothingMatches}</p>
					{/if}
					{#if shownParts.length > 0}
						<ContextMenuGroup>
							{#each shownParts as part (part.key)}
								<ContextMenuItem
									label={part.label}
									checked={ticked.includes(part.key)}
									onselect={() => (ticked = flip(ticked, part.key))}
								/>
							{/each}
						</ContextMenuGroup>
					{/if}
					{#if shownFolders.length > 0}
						<ContextMenuGroup label={WORDS.when.folders} heading>
							{#each shownFolders as folder (folder.key)}
								<ContextMenuItem
									label={folder.label}
									checked={tickedFolders.includes(folder.key)}
									onselect={() => (tickedFolders = flip(tickedFolders, folder.key))}
								/>
							{/each}
						</ContextMenuGroup>
					{/if}
				</ContextMenuItem>
			{/if}
			<ContextMenuItem
				label={WORDS.when.atQuiet}
				icon="schedule"
				onselect={() => void pressTask(task.id, 'quiet')}
			/>
			{#if task.dry}
				<ContextMenuItem
					label={WORDS.when.dryRun}
					note={WORDS.when.dryRunNote}
					icon="checklist"
					onselect={() => void pressTask(task.id, 'now', { dry: true })}
				/>
			{/if}
		{/if}
		{#if editable}
			<ContextMenuItem
				label={WORDS.when.settings}
				icon="edit"
				onselect={() => void drilldown.reveal(`importing.${row.id}-settings`)}
			/>
		{/if}
	</ContextMenuGroup>
{/if}

<style>
	/* The box over the parts, at the rows' inset with the gap a menu group keeps. */
	.narrowing {
		padding: var(--space-1);
	}

	.unmatched {
		margin: 0;
		padding: var(--space-2) var(--space-3);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
