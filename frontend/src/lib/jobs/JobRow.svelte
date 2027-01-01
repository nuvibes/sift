<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import HistorySentence from '$lib/components/common/HistorySentence.svelte';
	import MenuButton from '$lib/components/common/MenuButton.svelte';
	import PressSize from '$lib/components/common/PressSize.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import FileName from '$lib/components/organize/FileName.svelte';
	import type { IconName } from '$lib/design/icons';
	import { openAssetInstead } from '$lib/player/asset-view';
	import UnlockField from '$lib/settings-ui/UnlockField.svelte';
	import { session } from '$lib/shell/session.svelte';
	import { exactly, sayAgo } from '$lib/shell/when';
	import FailedWhy from './FailedWhy.svelte';
	import { shownState, stepsLine, type Job } from './family';
	import GridRow from './GridRow.svelte';
	import JobRow from './JobRow.svelte';
	import { COPY } from './JobsScreen.search';
	import { canCancel, canRetry } from './labels';
	import { capital } from './task-table';
	import { isFinished, type Queue, type Which } from './queue.svelte';
	import {
		chipOf,
		countOf,
		doingOf,
		doingPieces,
		fileOf,
		startsSaid,
		subjectOf,
		waitsFor,
		whyOf
	} from './row-words';

	interface Props {
		job: Job;
		step: boolean;
		queue: Queue;
		compact: boolean;
		now: number;
		unlocking: string | null;
		onunlock: (id: string) => void;
		onretry: (job: Job) => void;
		oncancel: (job: Job) => void;
		held?: string | null;
		which?: readonly Which[];
		onpause?: (job: Job, which: readonly Which[], paused: boolean) => void;
	}

	let {
		job,
		step,
		queue,
		compact,
		now,
		unlocking,
		onunlock,
		onretry,
		oncancel,
		held = null,
		which = [],
		onpause
	}: Props = $props();

	const shown = $derived(shownState(job));
	const line = $derived(step ? null : stepsLine(job.steps));
	const doing = $derived(doingOf(job, line));
	const folds = $derived(queue.folded && !step && (job.steps?.count ?? 0) > 0);
	const locked = $derived(job.waits_for_password && session.secretsLocked);
	const linked = $derived(
		job.steps?.failure && job.steps.count > 0 ? [] : (job.names?.reason ?? [])
	);
	const failed = $derived(linked.length > 0 || whyOf(job) !== null);
	const failures = $derived(shown === 'failed' ? 0 : (job.steps?.by_state.failed ?? 0));
	const waits = $derived(waitsFor(job, held));
	const isPaused = $derived(shown === 'paused' || job.pausing);
	const allImports = $derived(isPaused && which.some((one) => one.importing));
	const more = $derived(
		[
			doing,
			waits,
			allImports,
			failed,
			job.names?.which.length,
			folds,
			locked,
			job.attempts > 1
		].some(Boolean)
	);

	let said = $state<boolean | null>(null);
	const opened = $derived(more && (said ?? (shown === 'failed' || shown === 'blocked')));

	function toggle(): void {
		said = !opened;
		if (folds && said !== queue.isOpen(job.id)) void queue.toggle(job.id);
	}

	const pausable = $derived(which.length > 0 && !isFinished(shown));
	const retries = $derived(canRetry(job.state, job.max_attempts));
	const cancels = $derived(canCancel(shown) || isPaused);
	const pause = () => onpause?.(job, which, !isPaused);
	const resumeSays = $derived(allImports ? COPY.resumeImports : COPY.resume);
</script>

{#snippet name()}
	{#if job.type === 'download'}
		<a class="opens word-link" href="/downloads?job={job.id}"><FileName name={subjectOf(job)} /></a>
	{:else if shown === 'done' && fileOf(job)}
		{@const file = fileOf(job) ?? ''}
		<a
			class="opens word-link"
			href="/asset/{file}"
			onclick={(event) => openAssetInstead(event, file)}
		>
			<FileName name={subjectOf(job)} />
		</a>
	{:else if !job.subject && job.names?.title.length}
		<HistorySentence pieces={job.names.title} />
	{:else}
		<FileName name={subjectOf(job)} />
	{/if}
{/snippet}

{#snippet left()}
	{#if job.later && startsSaid(job.later, now)}
		<Tooltip label={exactly(job.later.at)}><span>{startsSaid(job.later, now)}</span></Tooltip>
	{/if}
{/snippet}

{#snippet last()}
	<Tooltip label={exactly(job.updated_at)}>
		<span>{capital(sayAgo(job.updated_at, now))}</span>
	</Tooltip>
{/snippet}

{#snippet press(label: string, icon: IconName, onclick: () => void, tip = label)}
	<Tooltip label={tip}>
		<Button tone="ghost" {icon} aria-label="{label}: {subjectOf(job)}" {onclick}>{label}</Button>
	</Tooltip>
{/snippet}

{#snippet resume()}{@render press(COPY.resume, 'play_arrow', pause, resumeSays)}{/snippet}
{#snippet again()}{@render press(COPY.tryAgain, 'sync', () => onretry(job))}{/snippet}

{#snippet presses()}
	{#if pausable && isPaused}
		{@render resume()}
	{:else if pausable}
		{@render press(COPY.pause, 'pause', pause)}
	{:else if retries}
		{@render again()}
	{:else}<span></span>{/if}
	{#if cancels}{@render press(COPY.cancel, 'close', () => oncancel(job))}{/if}
{/snippet}

{#snippet dots()}
	{#if pausable || retries || cancels}
		<MenuButton label={COPY.more(subjectOf(job))}>
			<ContextMenuGroup>
				{#if retries}
					<ContextMenuItem label={COPY.tryAgain} icon="sync" onselect={() => onretry(job)} />
				{/if}
				{#if pausable}
					<ContextMenuItem
						label={isPaused ? resumeSays : COPY.pause}
						icon={isPaused ? 'play_arrow' : 'pause'}
						onselect={pause}
					/>
				{/if}
				{#if cancels}
					<ContextMenuItem label={COPY.cancel} icon="close" onselect={() => oncancel(job)} />
				{/if}
			</ContextMenuGroup>
		</MenuButton>
	{/if}
{/snippet}

{#snippet detail()}
	{#if doing}
		<p><HistorySentence pieces={doingPieces(job, line)} what={doing} /></p>
	{/if}
	{#if waits}<p>{waits}</p>{/if}
	{#if allImports}<p>{COPY.resumesImports}</p>{/if}
	{#if failed}
		<FailedWhy of={subjectOf(job)} hover={linked.length > 0 ? null : job.error}>
			{#if linked.length > 0}<HistorySentence pieces={linked} />{:else}{whyOf(job)}{/if}
		</FailedWhy>
	{/if}
	{#if job.names?.which.length}
		<p><HistorySentence pieces={[]} detail={job.names.which} /></p>
	{/if}
	{#if job.attempts > 1}<p>{COPY.tries(job.attempts, job.max_attempts)}</p>{/if}
	{#if locked && unlocking === job.id}
		<div class="unlock">
			<PressSize size={undefined}><UnlockField layout="inline" focus /></PressSize>
		</div>
	{:else if locked}
		<p><Button tone="link" onclick={() => onunlock(job.id)}>{COPY.unlock}</Button></p>
	{/if}
	{#if folds && !queue.isOpen(job.id)}
		<p>
			<Button tone="link" onclick={() => void queue.toggle(job.id)}>{COPY.showSteps}</Button>
		</p>
	{/if}
{/snippet}

{#snippet steps()}
	{#if folds && queue.isOpen(job.id)}
		{@const listed = queue.stepsOf(job.id)}
		{#if listed === null}
			<div class="under"><Skeleton lines={1} /></div>
		{:else}
			{#each listed.jobs as one (one.id)}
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
			{/each}
			{#if listed.jobs.length < listed.total}
				<div class="under">
					<Button tone="ghost" onclick={() => void queue.moreSteps(job.id)}>
						{COPY.moreSteps}
					</Button>
				</div>
			{/if}
		{/if}
	{/if}
{/snippet}

<GridRow
	title={subjectOf(job)}
	{name}
	chip={chipOf(job, shown, held)}
	beside={failures > 0 ? COPY.stepsFailed(failures) : ''}
	count={countOf(job, shown)}
	{left}
	{last}
	ran={isFinished(shown)}
	part={step}
	{compact}
	{opened}
	ontoggle={more ? toggle : undefined}
	{presses}
	needed={pausable && isPaused ? resume : retries && shown === 'failed' ? again : undefined}
	{dots}
	{detail}
	rows={steps}
/>

<style>
	p {
		margin: 0;
		overflow-wrap: anywhere;
	}

	.opens {
		color: inherit;
		text-decoration: none;
	}

	.opens:hover,
	.opens:focus-visible {
		text-decoration: underline;
	}

	.under {
		grid-column: 1 / -1;
		padding-inline-start: var(--space-6);
		padding-block: var(--space-1);
	}

	.unlock {
		padding-block-start: var(--space-1);
	}
</style>
