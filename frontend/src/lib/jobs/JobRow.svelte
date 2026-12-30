<script lang="ts">
	import { Badge, Button, DataRow, DataRows, ProgressBar, Skeleton } from '$lib/components/common';
	import { openAssetInstead } from '$lib/player/asset-view';
	import type { BadgeState } from '$lib/components/common/Badge.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import { shownState, stepsLine, type Job } from './family';
	import { canCancel, canRetry } from './labels';
	import { COPY } from './JobsScreen.search';
	import UnlockField from '$lib/settings-ui/UnlockField.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { exactly, sayAgo } from '$lib/shell/when';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import type { Queue } from './queue.svelte';
	import { chipOf, doingOf, doingPieces, fileOf, startsSaid, subjectOf, whyOf } from './row-words';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import FileName from '$lib/components/organize/FileName.svelte';
	import FailedWhy from './FailedWhy.svelte';
	import JobRow from './JobRow.svelte';
	import PressSize from '$lib/components/common/PressSize.svelte';
	import { givePressSize } from '$lib/components/common/press-size';

	let {
		job,
		step,
		queue,
		compact,
		now,
		unlocking,
		onunlock,
		onretry,
		oncancel
	}: {
		job: Job;
		step: boolean;
		queue: Queue;
		compact: boolean;
		now: number;
		unlocking: string | null;
		onunlock: (id: string) => void;
		onretry: (job: Job) => void;
		oncancel: (job: Job) => void;
	} = $props();

	const state = $derived(shownState(job));
	const line = $derived(step ? null : stepsLine(job.steps));
	/* A failed row says why under its cells: the Task column is far too narrow for a sentence.
	   A phone's card is one column wide already, and compact keeps every row to one line. */
	const whole = $derived(state === 'failed' && !compact);
	const beneath = $derived(whole && !phoneWidth.yes);
	const folds = $derived(queue.folded && !step && (job.steps?.count ?? 0) > 0);

	/* The name runs on under the bar's place. When a run ended, or how often it was tried, runs on
	   under Time left where the row has nothing to say there. */
	const waits = $derived(job.state === 'running' || Boolean(job.later));
	const wide: Record<string, string> = { name: 'bar' };
	const wider: Record<string, string> = { ...wide, count: 'left' };
	const spans = $derived(phoneWidth.yes ? undefined : waits ? wide : wider);

	/* A row of a dense table: its presses are the small ones (`press-size`); on a phone the row is
	   a card, and its presses a finger's. */
	givePressSize(() => (phoneWidth.yes ? undefined : 'small'));
</script>

<!-- One row of the queue: a family's top row folded (its steps counted, one badge, failed if
     anything failed), a step under an opened family (`step`), or a step on a state's tab. -->
<DataRow
	{compact}
	indent={step ? 1 : 0}
	cells={phoneWidth.yes
		? { card: jobCard }
		: { name: named, status: badge, left: startsAt, count: age }}
	{spans}
	expanded={folds ? queue.isOpen(job.id) : undefined}
	ontoggle={folds ? () => void queue.toggle(job.id) : undefined}
	toggleLabel="the steps of {subjectOf(job)}"
>
	{#snippet actions()}
		<!-- Run again reads the row's own state; Cancel what the row shows, since a cancel of a
		     top calls off every step still to finish. -->
		{#if canRetry(job.state, job.max_attempts)}
			<Tooltip label="Try again">
				<Button tone="ghost" onclick={() => onretry(job)} aria-label="Try again, {subjectOf(job)}">
					<Icon name="sync" size={16} />
				</Button>
			</Tooltip>
		{/if}
		{#if canCancel(state)}
			<Tooltip label="Cancel">
				<Button tone="ghost" onclick={() => oncancel(job)} aria-label="Cancel: {subjectOf(job)}">
					<Icon name="close" size={16} />
				</Button>
			</Tooltip>
		{/if}
	{/snippet}
	{#snippet expansion()}
		{#if beneath}
			<div class="beneath" class:step>{@render why()}</div>
		{/if}
		{#if folds && queue.isOpen(job.id)}
			{@const opened = queue.stepsOf(job.id)}
			{#if opened === null}
				<div class="steps-note"><Skeleton lines={1} /></div>
			{:else}
				<DataRows items={opened.jobs} key={(one: Job) => one.id} label="Steps of {subjectOf(job)}">
					{#snippet row(one: Job)}
						<JobRow
							job={one}
							step={true}
							{queue}
							{compact}
							{now}
							{unlocking}
							{onunlock}
							{onretry}
							{oncancel}
						/>
					{/snippet}
				</DataRows>
				{#if opened.jobs.length < opened.total}
					<div class="steps-note">
						<Button tone="ghost" onclick={() => void queue.moreSteps(job.id)}>
							{COPY.moreSteps}
						</Button>
					</div>
				{/if}
			{/if}
		{/if}
	{/snippet}
</DataRow>
{#snippet named()}
	<span class="subject" class:compact>
		<!-- A download's row points at the Downloads screen (`?job=`), which knows its Site. A step
		     is titled and worded as a top row is, so a finished one stops saying what it did. -->
		{#if job.type === 'download'}
			<a class="what opens word-link" href="/downloads?job={job.id}">
				<FileName name={subjectOf(job)} />
			</a>
		{:else if state === 'done' && fileOf(job)}
			<!-- A finished row's result is what somebody wants to look at, and the name is what
			     they reach for. Bound out of the block so the handler closes over a string. -->
			{@const opened = fileOf(job) ?? ''}
			<a
				class="what opens word-link"
				href="/asset/{opened}"
				onclick={(event) => openAssetInstead(event, opened)}
			>
				<FileName name={subjectOf(job)} />
			</a>
		{:else if !job.subject && job.names?.title.length}
			<span class="what"><HistorySentence pieces={job.names.title} /></span>
		{:else}
			<span class="what"><FileName name={subjectOf(job)} /></span>
		{/if}
		{#if doingOf(job, line)}
			<span class="doing">
				<HistorySentence pieces={doingPieces(job, line)} what={doingOf(job, line) ?? ''} />
			</span>
		{/if}
		{#if !beneath}{@render why()}{/if}
		{#if job.names?.which.length}
			<span class="which"><HistorySentence pieces={[]} detail={job.names.which} /></span>
		{/if}
		{#if job.waits_for_password && session.secretsLocked}
			{#if unlocking === job.id}
				<span class="unlock-here">
					<PressSize size={undefined}><UnlockField layout="inline" focus /></PressSize>
				</span>
			{:else}
				<span class="unlock-door">
					<Button tone="link" onclick={() => onunlock(job.id)}>Unlock</Button>
				</span>
			{/if}
		{/if}
	</span>
{/snippet}
{#snippet why()}
	{#if job.names?.reason.length && (!job.steps?.failure || job.steps.count === 0)}
		{@const pieces = job.names.reason}
		{#snippet linked()}<HistorySentence {pieces} />{/snippet}
		{#if whole}
			<FailedWhy of={subjectOf(job)}>{@render linked()}</FailedWhy>
		{:else}
			<span class="why">{@render linked()}</span>
		{/if}
	{:else if whyOf(job)}
		<!-- Already redacted on the way into the queue. This is the screen a screenshot in a
		     bug report is most likely to be of, and a raw path would ride out on it. -->
		<!-- The tool's own words whole on the hover; a row that has not failed wraps to three lines,
		     and a failed one to two with a press for the rest. -->
		{#if whole}
			<FailedWhy of={subjectOf(job)} hover={job.error}>{whyOf(job)}</FailedWhy>
		{:else}
			<Tooltip label={job.error ?? whyOf(job) ?? ''}>
				<span class="why">{whyOf(job)}</span>
			</Tooltip>
		{/if}
	{/if}
{/snippet}
{#snippet badge()}
	{@const chip = chipOf(job, state)}
	<Badge state={chip.state} label={chip.label} />
{/snippet}
<!-- EACH COLUMN HOLDS WHAT ITS HEAD SAYS. -->
{#snippet startsAt()}
	{#if job.later}
		<!-- A moment that moves while the library changes is not counted down to: the row says what
		     it waits for. The whole moment is on the hover. -->
		<Tooltip label={exactly(job.later.at)}>
			<span class="scheduled">{startsSaid(job.later, now)}</span>
		</Tooltip>
	{/if}
{/snippet}
<!-- Progress: the bar of a row under way, when a finished row finished, and on a row tried more
     than once its tries. -->
{#snippet age()}
	{#if !phoneWidth.yes}{@render moving()}{/if}
	<span class="finished">
		{#if state === 'done' || state === 'failed' || state === 'canceled'}
			<Tooltip label={exactly(job.updated_at)}>
				<span class="when">{sayAgo(job.updated_at, now)}</span>
			</Tooltip>
		{/if}
		{@render tries()}
	</span>
{/snippet}
{#snippet moving()}
	{#if job.state === 'running'}
		<ProgressBar value={job.progress * 100} label={subjectOf(job)} />
	{/if}
{/snippet}
{#snippet tries()}
	{#if job.attempts > 1}
		<span class="attempts">try {job.attempts} of {job.max_attempts}</span>
	{/if}
{/snippet}
<!-- The job as a card on a phone: its name, then its state, when and its tries on one line, and
     its bar under them while it runs. The same cells the columns hold, one under another. -->
{#snippet jobCard()}
	<span class="card">
		{@render named()}
		<span class="card-facts">{@render badge()}{@render startsAt()}{@render age()}</span>
		{@render moving()}
	</span>
{/snippet}

<style>
	/* A row as a card on a phone: the cells one under another; the facts line wraps, not cuts. */
	.card {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		min-inline-size: 0;
		padding-block: var(--space-1);
	}

	.card-facts {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		column-gap: var(--space-3);
		row-gap: var(--space-1);
	}

	.subject {
		display: flex;
		flex-direction: column;
		gap: var(--space-half);
		min-width: 0;
	}

	/* Compact lays the subject along the row, so a two-line row reaches the compact floor too. */
	.subject.compact {
		flex-direction: row;
		align-items: baseline;
		gap: var(--space-2);
	}

	/* What "Show which" opens to takes a line of its own. */
	.subject.compact:has(.which) {
		flex-wrap: wrap;
	}

	/* Sharing a line, each part gives way, or the longest pushes the rest off the row's end. */
	.subject.compact .what,
	.subject.compact .doing,
	.subject.compact .why {
		display: block;
		flex: 0 1 auto;
		min-inline-size: 0;
		overflow: hidden;
		text-overflow: ellipsis;
		white-space: nowrap;
	}

	/* The name, what is being done and why WRAP rather than cut a word; compact lays them along. */
	.what {
		color: var(--sift-ink);
		font: var(--text-body);
		overflow-wrap: anywhere;
	}

	/* The job's name under its file's, one step down and muted: the file, then what happens to it. */
	.opens {
		color: inherit;
		text-decoration: none;
	}

	.opens:hover,
	.opens:focus-visible {
		text-decoration: underline;
	}

	.doing {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
		overflow-wrap: anywhere;
	}

	/* The note under an opened family, across the row's tracks rather than in the first. */
	.steps-note {
		grid-column: 1 / -1;
		padding-inline-start: var(--space-8);
		padding-block: var(--space-1);
	}

	/* The field a row parked for the password opens, under the sentence that asks for it. */
	.unlock-here,
	.unlock-door {
		display: block;
		margin-block-start: var(--space-1);
	}

	.why {
		display: -webkit-box;
		-webkit-box-orient: vertical;
		-webkit-line-clamp: 3;
		line-clamp: 3;
		overflow: hidden;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
		overflow-wrap: anywhere;
	}

	/* From the row's own edge, which the list pulls out a step from what opens under it. */
	.beneath {
		min-inline-size: 0;
		margin-inline-start: calc(var(--space-2) - var(--space-3));
		padding-block-end: var(--space-2);
	}

	.beneath.step {
		margin-inline-start: 0;
		padding-inline-start: var(--space-4);
	}

	/* A finished row's time and its tries, starting where the column's head does. */
	.finished {
		display: flex;
		flex-wrap: wrap;
		column-gap: var(--space-2);
	}

	.attempts,
	.when {
		color: var(--sift-ink-3);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
		white-space: nowrap;
	}

	/* An hour, or a sentence on what it waits for: it wraps in its column, clear of the state. */
	.scheduled {
		color: var(--sift-ink-3);
		font: var(--text-data);
		font-variant-numeric: tabular-nums;
	}
</style>
