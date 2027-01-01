<script lang="ts">
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import { applyFrozenOrder } from '$lib/components/common/frozen-order';
	import { LABELS, type BadgeState } from '$lib/components/common/Badge.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import Pager from '$lib/components/common/Pager.svelte';
	import Tabs from '$lib/components/common/Tabs.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { thing, type ToastPiece } from '$lib/components/common/toast-pieces';
	import { counted } from '$lib/entity/entity-counts';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { momentary } from '$lib/tips/greyed';
	import { pile, shownState, type Job } from './family';
	import JobRow from './JobRow.svelte';
	import { COPY } from './JobsScreen.search';
	import { kindChoices } from './kinds';
	import { offeredWhileViewing } from './labels';
	import { QUEUE_PAGE, type JobState, type Queue, type Took, type Which } from './queue.svelte';
	import { aboutOf, consequenceFor, fileOf, heldNow, oneTask, subjectOf } from './row-words';
	import TaskGrid from './TaskGrid.svelte';

	interface Props {
		queue: Queue;
		now: number;
		compact?: boolean;
		pauses: (job: Job, paused: boolean) => readonly Which[];
	}

	let { queue, now, compact = $bindable(false), pauses }: Props = $props();

	const jobs = $derived(queue.listed?.jobs ?? []);
	const counts = $derived(queue.page?.counts ?? {});

	let frozen = $state<string[] | null>(null);
	const shown = $derived(applyFrozenOrder(jobs, frozen, (job) => job.id));
	const hold = () => (frozen ??= shown.map((job) => job.id));
	function letGo(event: FocusEvent): void {
		const next = event.relatedTarget;
		if (next instanceof Node && (event.currentTarget as HTMLElement).contains(next)) return;
		frozen = null;
	}

	const STATES: JobState[] = [
		'running',
		'queued',
		'blocked',
		'paused',
		'failed',
		'canceled',
		'done'
	];

	const ALL = 'all';
	const tallies = $derived<Record<string, number>>(queue.page?.tallies ?? {});
	const present = $derived(
		STATES.filter((state) => (tallies[state] ?? 0) > 0 || state === queue.filter)
	);
	const tabs = $derived([
		{ id: ALL, label: COPY.list.all, count: queue.page ? (tallies.all ?? 0) : undefined },
		...present.map((state) => ({
			id: state,
			label: LABELS[state as BadgeState],
			count: queue.page ? (tallies[state] ?? 0) : undefined,
			attention: state === 'blocked' ? COPY.list.blockedWaits : undefined
		}))
	]);

	const EVERY_KIND = 'all';
	const remembered: Record<string, string> = {};
	$effect(() => {
		Object.assign(remembered, queue.page?.names ?? {});
	});
	const kinds = $derived([
		{ value: EVERY_KIND, label: COPY.list.everything },
		...kindChoices(queue.page, queue.kind, COPY.list.older, remembered)
	]);

	const listId = $props.id();

	let unlocking = $state<string | null>(null);

	function named(job: Job): ToastPiece | string {
		const file = fileOf(job);
		if (file) return thing('asset', file, subjectOf(job));
		return aboutOf(job) ?? `the task \u201c${job.name}\u201d`;
	}

	let confirming = $state<Job | null>(null);
	let confirmOpen = $state(false);

	async function cancel(): Promise<void> {
		const job = confirming;
		if (!job) return;
		try {
			await queue.cancel(job.id);
		} catch (error) {
			toasts.show(["Sift couldn't cancel ", named(job)], { tone: 'error', failure: error });
		}
	}

	async function retry(job: Job): Promise<void> {
		try {
			await queue.retry(job.id);
		} catch (error) {
			toasts.show(["Sift couldn't run ", named(job), ' again'], { tone: 'error', failure: error });
		}
	}

	async function pause(job: Job, which: readonly Which[], paused: boolean): Promise<void> {
		try {
			await queue.pause(which, paused);
		} catch (error) {
			const said = paused ? COPY.cannotPause : COPY.cannotResume;
			toasts.show(said(subjectOf(job)), { tone: 'error', failure: error });
		}
	}

	const failures = $derived(counts.failed ?? 0);
	const canceled = $derived(counts.canceled ?? 0);
	const offered = (state: JobState) =>
		queue.kind === null && offeredWhileViewing(queue.filter, state) && (counts[state] ?? 0) > 0;
	const failedOffered = $derived(offered('failed'));
	const canceledOffered = $derived(offered('canceled'));

	let busy = $state(false);
	let clearOpen = $state(false);
	let resumeOpen = $state(false);

	async function press(
		act: () => Promise<Took>,
		one: { was: string; did: string },
		many: (n: number) => string,
		failed: string
	): Promise<void> {
		busy = true;
		try {
			const { count, task } = await act();
			toasts.show(count === 1 ? [...oneTask(task, one.was), one.did] : many(count), {
				tone: 'success'
			});
		} catch (error) {
			toasts.show(failed, { tone: 'error', failure: error });
		} finally {
			busy = false;
		}
	}

	const retryFailed = () =>
		press(
			() => queue.retryFailed(),
			{ was: '', did: ' is queued to run again' },
			(n) => `${counted(n)} tasks are queued to run again`,
			"Sift couldn't run the failed tasks again"
		);
	const resumeCanceled = () =>
		press(
			() => queue.retryCanceled(),
			{ was: 'canceled ', did: ' resumed' },
			(n) => `${counted(n)} canceled tasks resumed`,
			"Sift couldn't resume the canceled tasks"
		);
	const clearFailed = () =>
		press(
			() => queue.clearFailed(),
			{ was: 'failed ', did: ' was cleared' },
			(n) => `${counted(n)} failed tasks were cleared`,
			"Sift couldn't clear the tasks"
		);
	const clearCanceled = () =>
		press(
			() => queue.clearCanceled(),
			{ was: 'canceled ', did: ' was cleared' },
			(n) => `${counted(n)} canceled tasks were cleared`,
			"Sift couldn't clear the tasks"
		);
</script>

<div class="queue">
	<div class="head">
		<SectionHeading id="tasks.queue" ruled={false}>{COPY.list.heading}</SectionHeading>
		<div class="strip">
			<Tabs
				{tabs}
				current={queue.filter ?? ALL}
				onselect={(id: string) => queue.setFilter(id === ALL ? null : (id as JobState))}
				controls={listId}
				label="Which tasks to show"
			/>
		</div>
		<div class="narrow">
			<Tooltip label={COPY.list.type.help}>
				<span class="kind">
					<Select
						label={COPY.list.type.label}
						value={queue.kind ?? EVERY_KIND}
						options={kinds}
						onValueChange={(next) => void queue.setKind(next === EVERY_KIND ? null : next)}
					/>
				</span>
			</Tooltip>
			<MenuButton label="What you can do with these tasks">
				{#if failedOffered || canceledOffered}
					<ContextMenuGroup>
						{#if canceledOffered}
							<ContextMenuItem
								label="Resume the {pile(canceled, tallies.canceled, 'canceled')}"
								icon="play_arrow"
								disabled={momentary(busy)}
								onselect={() => (resumeOpen = true)}
							/>
						{/if}
						{#if failedOffered}
							<ContextMenuItem
								label="Try again ({pile(failures, tallies.failed, 'failed')})"
								icon="sync"
								disabled={momentary(busy)}
								onselect={() => void retryFailed()}
							/>
						{/if}
					</ContextMenuGroup>
				{/if}
				<ContextMenuGroup>
					<ContextMenuItem
						label="Compact rows"
						checked={compact}
						onselect={() => (compact = !compact)}
					/>
				</ContextMenuGroup>
				{#if failedOffered || canceledOffered}
					<ContextMenuGroup>
						{#if canceledOffered}
							<ContextMenuItem
								label="Clear the {pile(canceled, tallies.canceled, 'canceled')}"
								icon="delete"
								destructive
								disabled={momentary(busy)}
								onselect={() => (clearOpen = true)}
							/>
						{/if}
						{#if failedOffered}
							<ContextMenuItem
								label="Clear the {pile(failures, tallies.failed, 'failed')}"
								icon="delete"
								destructive
								disabled={momentary(busy)}
								onselect={() => void clearFailed()}
							/>
						{/if}
					</ContextMenuGroup>
				{/if}
			</MenuButton>
		</div>
	</div>

	<!-- svelte-ignore a11y_no_noninteractive_element_interactions -->
	<div
		id={listId}
		role="tabpanel"
		tabindex="-1"
		aria-label={COPY.list.heading}
		onpointerenter={hold}
		onpointerleave={() => (frozen = null)}
		onfocusin={hold}
		onfocusout={letGo}
	>
		{#if queue.listed === null}
			{#if !queue.problem}<Skeleton lines={3} />{/if}
		{:else if jobs.length === 0}
			<Empty scope="block">
				{#if queue.kind !== null}
					{queue.filter === null ? COPY.list.noneOfType : COPY.list.noneOfTypeInState}
				{:else}
					{queue.filter === null ? COPY.nothingRuns : COPY.list.noneInState}
				{/if}
			</Empty>
		{:else}
			<TaskGrid label={COPY.list.heading}>
				{#each shown as job (job.id)}
					<JobRow
						{job}
						step={false}
						{queue}
						{compact}
						{now}
						{unlocking}
						onunlock={(id) => (unlocking = id)}
						onretry={(one) => void retry(one)}
						oncancel={(one) => ([confirming, confirmOpen] = [one, true])}
						held={heldNow(queue.page)}
						which={pauses(job, shownState(job) === 'paused' || job.pausing)}
						onpause={(one, which, paused) => void pause(one, which, paused)}
					/>
				{/each}
			</TaskGrid>
			{@const total = queue.listed.total}
			{#if total > QUEUE_PAGE}
				{@const page = (offset: number) => void queue.goTo(offset)}
				<Pager
					offset={queue.offset}
					shown={jobs.length}
					{total}
					noun="tasks"
					perPage={QUEUE_PAGE}
					onfirst={() => page(0)}
					onprevious={() => page(queue.offset - QUEUE_PAGE)}
					onnext={() => page(queue.offset + QUEUE_PAGE)}
					onlast={() => page(Math.floor((total - 1) / QUEUE_PAGE) * QUEUE_PAGE)}
					onjump={(position) => page(Math.floor((position - 1) / QUEUE_PAGE) * QUEUE_PAGE)}
				/>
			{/if}
		{/if}
	</div>
</div>

<ConfirmDialog
	bind:open={confirmOpen}
	title={confirming ? `Cancel ${subjectOf(confirming)}?` : 'Cancel this task?'}
	consequence={confirming ? consequenceFor(confirming) : ''}
	confirmLabel="Cancel task"
	cancelLabel="Keep running"
	destructive={false}
	onconfirm={() => void cancel()}
/>

<ConfirmDialog
	bind:open={clearOpen}
	title={canceled === 1 ? 'Clear the canceled task?' : `Clear ${counted(canceled)} canceled tasks?`}
	consequence="This permanently deletes canceled tasks from this list. To run a task again, resume it first. It doesn't delete work that's already done or change your files."
	confirmLabel="Clear tasks"
	destructive={true}
	onconfirm={() => void clearCanceled()}
/>

<ConfirmDialog
	bind:open={resumeOpen}
	title={canceled === 1
		? 'Resume the canceled task?'
		: `Resume ${counted(canceled)} canceled tasks?`}
	consequence="Resumed tasks continue from where they stopped. In a large library this can take hours, and you can cancel them again."
	confirmLabel="Resume tasks"
	destructive={false}
	onconfirm={() => void resumeCanceled()}
/>

<style>
	.queue {
		container: queue / inline-size;
		margin-block-start: var(--space-6);
	}

	.head {
		display: flex;
		align-items: center;
		gap: var(--space-2) var(--space-4);
		padding-block-end: var(--space-2);
	}

	.head > :global(.section-heading) {
		flex: none;
		margin: 0;
	}

	.strip {
		min-inline-size: 0;
		margin-inline-start: auto;
	}

	.narrow {
		display: flex;
		flex: none;
		align-items: center;
		gap: var(--space-1);
	}

	.kind {
		display: flex;
		justify-content: flex-end;
		inline-size: calc(11 * var(--space-4));
	}

	@container queue (max-width: 74.99rem) {
		.head {
			flex-wrap: wrap;
		}

		.strip {
			order: 1;
			flex: 1 0 100%;
			margin: 0;
		}

		.narrow {
			margin-inline-start: auto;
		}
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.head {
			flex-wrap: wrap;
		}

		.head > :global(.section-heading),
		.strip {
			flex: 1 0 100%;
			margin: 0;
		}

		.narrow {
			inline-size: 100%;
		}

		.kind {
			flex: 1;
			justify-content: flex-start;
			min-inline-size: 0;
		}
	}
</style>
