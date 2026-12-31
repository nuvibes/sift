<script lang="ts">
	/* Over the table: what is still to finish, and the four presses that reach every task, each with
	 * the number it reaches. Run all counts tasks; the other three count runs of the queue. */
	import {
		Button,
		ConfirmDialog,
		FirstFew,
		Hint,
		HistorySentence,
		Note,
		Panel,
		SettingLink,
		ShowMore,
		Skeleton
	} from '$lib/components/common';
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
	/* A pause of nothing yet still keeps what starts next from starting. */
	const unfinished = $derived(runs?.unfinished ?? 0);
	const paused = $derived(runs?.paused ?? 0);
	const toPause = $derived(runs?.to_pause ?? 0);
	const anyPaused = $derived(
		queue.paused || paused > 0 || groups.some((one) => one.rows.some((row) => row.paused))
	);

	let busy = $state(false);

	/* What the last Run all did, until the next press or its own close. */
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

	/* A task no pass or chore draws stands by its own record, read again with the queue's. */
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
				// A task of two rows is counted as the button counted it, once a row.
				const counted = rows.filter((row) => row.run && tasks.has(row.run.task)).length;
				return Math.max(counted, tasks.size);
			};
			ran = { answer, off, started: came('started'), idle: came('up_to_date') };
			await queue.refresh();
		}, words.cannotRun);

	/* CANCEL ALL ASKS FIRST, over the runs it ends and what each still has to do. */
	let asking = $state(false);
	let listed = $state<Job[] | null>(null);
	const few = new FirstFew(() => listed?.length ?? 0);
	/* Every row still to finish, the steps folded under the runs among them. */
	const steps = $derived.by(() => {
		const counts = queue.page?.counts ?? {};
		const every = Object.entries(counts).reduce(
			(sum, [state, many]) => (isFinished(state) ? sum : sum + many),
			0
		);
		return every - placedForLater(queue.page);
	});

	/* A run's own row is a step of it while it is not over. */
	const stepsOf = (job: Job): [number, boolean] => {
		// A count that stopped at the server's cap is a floor.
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
			// The question stands without its list: the count and the sum are the page's own.
			listed = [];
		}
	}

	const cancelAll = () =>
		doing(async () => {
			const { count, task } = await queue.cancelAll();
			sayCanceled(count, task);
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
	<!-- What started, and each task that could not with why, until the next press. -->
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

	.ran > :global(.icon) {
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
