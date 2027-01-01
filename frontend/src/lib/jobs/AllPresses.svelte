<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import Note from '$lib/components/common/Note.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import SettingLink from '$lib/components/common/SettingLink.svelte';
	import ShowMore from '$lib/components/common/ShowMore.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import { FirstFew } from '$lib/components/common/show-more.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import type { IconName } from '$lib/design/icons';
	import { counted } from '$lib/entity/entity-counts';
	import { REGISTRY_HOME, labelFor } from '$lib/settings-ui/sections';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { GREYED, momentary } from '$lib/tips/greyed';
	import { placedForLater, queueGlance, stepsLeft, type Job } from './family';
	import { COPY } from './JobsScreen.search';
	import { isFinished, type Queue } from './queue.svelte';
	import { sayCanceled, subjectOf } from './row-words';
	import { toRun, whatIsOff, type TaskGroup, type TaskRow } from './task-table';
	import { taskList, type RanAll } from './tasks.svelte';

	interface Props {
		queue: Queue;
		groups: readonly TaskGroup[];
		onshowfailed: () => void;
	}

	let { queue, groups, onshowfailed }: Props = $props();

	const words = COPY.all;
	const runs = $derived(queue.runs);
	const running = $derived(toRun(groups));
	const glance = $derived(queueGlance(queue.page, queue.folded));
	const failures = $derived(queue.page?.tallies?.failed ?? 0);
	const unfinished = $derived(runs?.unfinished ?? 0);
	const paused = $derived(runs?.paused ?? 0);
	const toPause = $derived(runs?.to_pause ?? 0);
	const anyPaused = $derived(
		queue.paused || paused > 0 || groups.some((one) => one.rows.some((row) => row.paused))
	);

	let busy = $state(false);

	let ran = $state<{ answer: RanAll; off: TaskRow[]; started: number; idle: number } | null>(null);
	const refused = $derived(
		(ran?.answer.tasks ?? []).filter((one) => one.outcome === 'refused' || one.outcome === 'paused')
	);

	async function doing(act: () => Promise<void>, failed: string): Promise<void> {
		busy = true;
		ran = null;
		try {
			await act();
		} catch (error) {
			toasts.show(failed, { tone: 'error', failure: error });
		} finally {
			busy = false;
		}
	}

	const both = async (act: Promise<void>) => {
		await act;
		await taskList.load();
	};

	const runAll = () =>
		doing(async () => {
			const { rows, tasks } = running;
			const off = groups.flatMap((one) => one.rows).flatMap(whatIsOff);
			const answer = await taskList.runAll(tasks);
			const came = (to: string) => {
				const tasks = new Set(
					answer.tasks.filter((one) => one.outcome === to).map((one) => one.task)
				);
				const counted = rows.filter((row) => row.run && tasks.has(row.run.task)).length;
				return Math.max(counted, tasks.size);
			};
			ran = { answer, off, started: came('started'), idle: came('up_to_date') };
			await queue.refresh();
		}, words.cannotRun);

	let asking = $state(false);
	let listed = $state<Job[] | null>(null);
	const few = new FirstFew(() => listed?.length ?? 0);
	const steps = $derived.by(() => {
		const counts = queue.page?.counts ?? {};
		const every = Object.entries(counts).reduce(
			(sum, [state, many]) => (isFinished(state) ? sum : sum + many),
			0
		);
		return every - placedForLater(queue.page);
	});

	const stepsOf = (job: Job): [number, boolean] => {
		if (job.steps?.at_least) return [job.steps.cap, true];
		return [Math.max(1, stepsLeft(job.steps) + (isFinished(job.state) ? 0 : 1)), false];
	};

	async function ask(): Promise<void> {
		ran = null;
		listed = null;
		asking = true;
		try {
			listed = await queue.unfinished();
		} catch {
			listed = [];
		}
	}

	const cancelAll = () =>
		doing(async () => {
			sayCanceled(await queue.cancelAll());
		}, COPY.all.cannotCancel);
</script>

{#snippet press(
	label: string,
	icon: IconName,
	many: number,
	tip: string,
	greyed: string,
	onclick: () => void
)}
	<Hint heading={label} sentence={greyed || tip} stretch={phoneWidth.yes}>
		<Button
			{icon}
			aria-label="{label}, {counted(many)}"
			disabled={greyed !== '' || momentary(busy)}
			{onclick}
		>
			{label} <span class="many">{counted(many)}</span>
		</Button>
	</Hint>
{/snippet}

<div class="all" id="tasks.activity">
	<p class="glance" data-glance data-live="sometimes">
		{#if glance.length > 0}<HistorySentence pieces={glance} />{:else if queue.page}
			{COPY.nothingRuns}
		{/if}
		{#if failures > 0}
			<Button tone="link" onclick={onshowfailed}>{COPY.list.showFailed}</Button>
		{/if}
	</p>
	<div class="four" role="group" aria-label={COPY.all.group}>
		{@render press(
			words.run,
			'play_arrow',
			running.rows.length,
			words.runs(running.rows.length),
			queue.paused ? GREYED.pausedFirst : running.rows.length === 0 ? GREYED.noTaskToRun : '',
			() => void runAll()
		)}
		{@render press(
			words.pause,
			'pause',
			toPause,
			words.pauses(toPause),
			queue.paused ? GREYED.allPaused : '',
			() => void doing(() => both(queue.pause([{}], true)), words.cannotPause)
		)}
		{@render press(
			words.resume,
			'play_arrow',
			paused,
			words.resumes(paused),
			anyPaused ? '' : GREYED.nonePaused,
			() => void doing(() => both(queue.resumeAll()), words.cannotResume)
		)}
		{@render press(
			words.cancel,
			'close',
			unfinished,
			words.cancels(unfinished),
			unfinished === 0 ? GREYED.noRuns : '',
			() => void ask()
		)}
	</div>
</div>

{#if ran}
	<div class="ran-block">
		<Panel edge={false} corner="md">
			<div class="ran" role="status">
				<Icon name="info" size={16} />
				<div class="said">
					<p>
						{words.ran(ran.started, refused.length + ran.off.length, ran.idle)}
						{#if ran.answer.benchmark_first}{words.benchmark}{/if}
					</p>
					{#each refused as one (one.task)}
						<p><b>{one.title}</b> {one.said ?? COPY.isPaused}</p>
					{/each}
					{#each ran.off as { id, title, task } (id)}
						{@const section = REGISTRY_HOME[task?.off?.section ?? ''] ?? 'tasks'}
						<p>
							<b>{title}</b>
							{words.turnedOff}
							<SettingLink {section} setting={task?.off?.key ?? ''}>
								{labelFor(section)}
							</SettingLink>.
						</p>
					{/each}
				</div>
				<Tooltip label={words.close}>
					<Button tone="ghost" icon="close" aria-label={words.close} onclick={() => (ran = null)} />
				</Tooltip>
			</div>
		</Panel>
	</div>
{/if}

{#if queue.paused}
	<div class="note" data-live="sometimes"><Note>{COPY.pausedAll}</Note></div>
{/if}

{#snippet runsToCancel()}
	<div class="to-cancel">
		{#if listed === null}
			<Skeleton lines={3} />
		{:else}
			<ul aria-label={words.list}>
				{#each few.of(listed) as job (job.id)}
					<li>
						<span class="which">{subjectOf(job)}</span>
						<span>{words.steps(...stepsOf(job))}</span>
					</li>
				{/each}
				<li class="sum">
					<span>{words.sum(unfinished)}</span>
					<span>{words.steps(Math.max(steps, unfinished))}</span>
				</li>
			</ul>
			<ShowMore of={few} count={false} />
		{/if}
		<p>{words.consequence}</p>
	</div>
{/snippet}

<ConfirmDialog
	bind:open={asking}
	title={words.title(unfinished)}
	consequence={words.consequence}
	says={false}
	extra={runsToCancel}
	confirmLabel={words.confirm}
	cancelLabel="Keep running"
	destructive={false}
	onconfirm={() => void cancelAll()}
/>

<style>
	.all {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: space-between;
		gap: var(--space-4);
		padding-block: var(--space-3);
		border-block: 1px solid var(--sift-line);
		margin-block-end: var(--space-4);
	}

	.glance {
		flex: 1 1 11rem;
		margin: 0;
		min-inline-size: 0;
		color: var(--sift-ink-2);
		font: var(--text-body);
		font-variant-numeric: tabular-nums;
	}

	.four {
		display: flex;
		flex-wrap: wrap;
		gap: var(--space-2);
	}

	.many {
		margin-inline-start: var(--space-1);
		color: var(--sift-ink-3);
		font: var(--text-label);
		font-variant-numeric: tabular-nums;
	}

	.note {
		margin-block-end: var(--space-4);
	}

	.ran-block {
		margin-block-end: var(--space-4);
	}

	.ran {
		display: flex;
		align-items: flex-start;
		gap: var(--space-2);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.ran.ran > :global(.icon) {
		flex: none;
		margin-block-start: 0.125rem;
	}

	.said {
		flex: 1;
		min-inline-size: 0;
	}

	.said p {
		margin: 0;
	}

	.said p + p {
		margin-block-start: var(--space-1);
	}

	.said b {
		margin-inline-end: var(--space-1);
		color: var(--sift-ink);
		font-weight: 600;
	}

	.to-cancel {
		margin-block-end: var(--space-4);
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.to-cancel ul {
		margin: var(--space-3) 0 0;
		padding: 0;
		list-style: none;
	}

	.to-cancel li {
		display: flex;
		justify-content: space-between;
		gap: var(--space-4);
		padding-block: var(--space-2);
		font-variant-numeric: tabular-nums;
	}

	.to-cancel li + li {
		border-block-start: 1px solid var(--sift-line);
	}

	.which {
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	.sum {
		color: var(--sift-ink);
		font-weight: 600;
	}

	.to-cancel p {
		margin: var(--space-4) 0 0;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.all {
			display: block;
		}

		.four {
			display: grid;
			grid-template-columns: 1fr 1fr;
			margin-block-start: var(--space-3);
		}

		.four > :global(*),
		.four :global(button.btn) {
			inline-size: 100%;
		}
	}
</style>
