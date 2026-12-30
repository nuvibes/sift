<script lang="ts">
	/* A task's dry run on its row: that one is going, and the report of the last. */
	import { Badge, Button, Popover, Tooltip } from '$lib/components/common';
	import { counted } from '$lib/entity/entity-counts';
	import { COPY } from '$lib/settings-ui/ScheduledTasks.search';
	import { exactly, sayAgo } from '$lib/shell/when';
	import type { TaskView } from './tasks.svelte';

	let { task, now }: { task: TaskView; now: number } = $props();

	/** How the last dry run ended, and its report for the panel. */
	function drySaid({ ended_at, outcome }: NonNullable<TaskView['dry_run']>): string {
		const when = sayAgo(ended_at, now);
		return outcome === 'failed' ? COPY.when.lastDryFailed(when) : COPY.when.lastDry(when);
	}

	/* A dry run's report, closed the way every one of them is. */
	const NOTHING_CHANGED = 'Nothing was changed.';

	/** The names a report did not list, counted: "and 1,575 more". */
	function andMore(count: number): string {
		return `and ${counted(count)} more`;
	}
</script>

<p class="dry-run">
	{#if task.dry_running}
		<!-- Said until the report lands, since a plan of the whole library can take a while
		     and the row would otherwise say nothing about the press at all. A run going now,
		     so the In progress chip, its word saying which run. -->
		<span data-fact="dry-running"><Badge state="running" label={COPY.when.dryRunning} /></span>
	{/if}
	{#if task.dry_run}
		<!-- The phrase says when; the report opens beside it, on hover or on a press. -->
		{@const dry = task.dry_run}
		<Popover hover label={COPY.when.dryReport} side="bottom" align="start" width="min(28rem, 90vw)">
			{#snippet trigger({ props })}
				<Button {...props} tone="link" class={dry.outcome === 'failed' ? 'dry failed' : 'dry'}>
					{drySaid(dry)}
				</Button>
			{/snippet}
			{#if dry.report && dry.outcome !== 'failed'}
				<!-- The report as rows: what it would do, how many of each, the first of them by
				     name, what cannot run and why, and that nothing was changed. -->
				{@const report = dry.report}
				<div class="report">
					{#if report.headline}<p class="headline">{report.headline}</p>{/if}
					{#if report.parts.length > 0}
						<dl class="counts">
							{#each report.parts as part (part.label)}
								<div>
									<dt>{part.label}</dt>
									<dd>{counted(part.count)}</dd>
								</div>
							{/each}
						</dl>
					{/if}
					{#if report.names.length > 0}
						<div class="listed">
							<p class="named">{report.named}</p>
							<ul class="names">
								{#each report.names as name, at (at)}
									<li><Tooltip label={name}><span class="cut">{name}</span></Tooltip></li>
								{/each}
								{#if report.more > 0}<li class="more">{andMore(report.more)}</li>{/if}
							</ul>
						</div>
					{/if}
					{#each report.cannot as why (why)}<p class="cannot">{why}</p>{/each}
					<p class="unchanged">{NOTHING_CHANGED}</p>
				</div>
			{:else}
				<p class="report">{dry.said ?? exactly(dry.ended_at)}</p>
			{/if}
		</Popover>
	{/if}
</p>

<style>
	.dry-run {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-1) var(--space-3);
		margin: 0;
	}

	/* The last dry run, said as a fact on the foot in the foot's own ink; its report opens
	   beside it. */
	.dry-run :global(.dry) {
		font: inherit;
		color: inherit;
		text-decoration: underline dotted;
		text-underline-offset: 0.15em;
	}

	.dry-run :global(.dry.failed) {
		color: var(--sift-bad-text);
	}

	/* What the run cannot do and why, in the failure's ink: the one part of a report to act on. */
	.cannot {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-bad-text);
	}

	/* The report, at the panel's reading size; a long file name breaks rather than widening it. */
	.report {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
		overflow-wrap: anywhere;
	}

	/* As rows: the sentence first, then each count beside its label, the names as a list, and
	   the close. */
	div.report {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	div.report p {
		margin: 0;
	}

	.headline {
		color: var(--sift-ink);
	}

	/* Each count on its own row, the number at the row's end in figures that line up. */
	.counts {
		display: grid;
		grid-template-columns: minmax(0, 1fr) auto;
		column-gap: var(--space-4);
		row-gap: var(--space-1);
		margin: 0;
	}

	.counts > div {
		display: contents;
	}

	.counts dd {
		margin: 0;
		text-align: end;
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink);
	}

	/* The names under their heading, closer to it than to the blocks around them. */
	.listed {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.named {
		font: var(--text-label);
		color: var(--sift-ink-3);
	}

	.names {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
		margin: 0;
		padding: 0;
		list-style: none;
	}

	/* One name to a line, cut at the end rather than broken mid-extension ("j" over "pg"); the
	   whole name is on the app's own tooltip. */
	.cut {
		display: block;
		overflow: hidden;
		white-space: nowrap;
		text-overflow: ellipsis;
	}

	.names .more,
	.unchanged {
		color: var(--sift-ink-3);
	}
</style>
