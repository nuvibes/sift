<script lang="ts">
	import type { ServerHealth } from '$lib/shell/health';
	import type { SelfTest } from '$lib/shell/selftest';
	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import Fold from '$lib/components/common/Fold.svelte';
	import { copyText } from '$lib/shell/clipboard';
	import { COPY, KEEPING_UP_ANCHOR } from './Performance.search';

	let { health, selfTest }: { health: ServerHealth; selfTest: SelfTest | null } = $props();

	const COPIED_FOR = 2000;

	const WIDE_READ_ROWS = 500;
	const NOTICEABLE_SECONDS = 0.25;

	function readablePause(seconds: number): string {
		if (seconds < 0.1) return COPY.pause.tiny;
		return COPY.pause.seconds(seconds.toFixed(1));
	}

	function roundedMicroseconds(measured: number): string {
		return Math.round(measured).toLocaleString();
	}

	type Instrument = 'loop' | 'threads' | 'database' | 'queue';

	interface Reading {
		kind: Instrument;
		name: string;
		longest: number;
		times: number;
		now: number | null;
	}

	const readings = $derived.by((): Reading[] => {
		if (!health) return [];
		const found: Reading[] = [
			{
				kind: 'loop',
				name: COPY.keepingUp.loop,
				longest: health.loop.worstLagSeconds,
				times: Math.max(0, health.loop.heldCount - (selfTest?.held_while_measuring ?? 0)),
				now: null
			}
		];
		if (health.threads) {
			found.push({
				kind: 'threads',
				name: COPY.keepingUp.threads,
				longest: health.threads.worstWaitSeconds,
				times: Math.max(0, health.threads.fullCount - (selfTest?.full_while_measuring ?? 0)),
				now: health.threads.waitingSeconds
			});
		}
		if (health.database) {
			found.push({
				kind: 'database',
				name: COPY.keepingUp.database,
				longest: health.database.worstWaitSeconds,
				times: health.database.fullCount,
				now: health.database.waitingSeconds
			});
		}
		if (health.queue) {
			found.push({
				kind: 'queue',
				name: COPY.keepingUp.queue,
				longest: health.queue.worstSeconds,
				times: health.queue.overCount,
				now: health.queue.latestSeconds
			});
		}
		return found;
	});

	const waitingNow = $derived(
		readings
			.filter((one) => one.now !== null && one.now >= NOTICEABLE_SECONDS)
			.sort((a, b) => (b.now ?? 0) - (a.now ?? 0))[0]
	);

	const verdict = $derived.by((): string => {
		if (waitingNow && waitingNow.kind !== 'loop' && waitingNow.now !== null) {
			return COPY.keepingUp.now[waitingNow.kind](readablePause(waitingNow.now));
		}
		const felt = readings.filter((one) => one.times > 0);
		const caused = (selfTest?.held_while_measuring ?? 0) + (selfTest?.full_while_measuring ?? 0);
		const measuring =
			caused > 0 ? ` ${COPY.keepingUp.measuring(COPY.keepingUp.times(caused))}` : '';
		if (felt.length === 0) return `${COPY.keepingUp.yes}${measuring}`;
		const worst = felt.reduce((most, one) => (one.longest > most.longest ? one : most));
		return `${COPY.keepingUp.was[worst.kind](
			COPY.keepingUp.times(worst.times),
			readablePause(worst.longest)
		)}${measuring}`;
	});

	const ON_A_SHARE = 'share';
	const NO_CONFINED_START = 'unavailable';

	const unprotected = $derived.by(() => {
		const lost = health.confinement;
		if (!lost || lost.lost <= 0) return null;
		const reasons = Object.entries(lost.byWhy)
			.sort(([a, one], [b, other]) => other - one || a.localeCompare(b))
			.map(([why, count]) => ({
				why,
				said: COPY.keepingUp.unprotected.reason(
					why === ON_A_SHARE
						? COPY.keepingUp.unprotected.share
						: why === NO_CONFINED_START
							? COPY.keepingUp.unprotected.refused
							: COPY.keepingUp.unprotected.program(why),
					COPY.keepingUp.times(count)
				)
			}));
		return {
			lead: COPY.keepingUp.unprotected.lead(COPY.keepingUp.times(lost.lost)),
			reasons,
			expected: reasons.every((one) => one.why === ON_A_SHARE)
		};
	});

	let reportCopied = $state(false);

	async function copyReport(): Promise<void> {
		if (!health) return;
		const lines = [
			`${COPY.keepingUp.what}\t${COPY.keepingUp.longest}\t${COPY.keepingUp.timesHeading}\t${COPY.keepingUp.rightNow}`,
			...readings.map(
				(one) =>
					`${one.name}\t${readablePause(one.longest)}\t${one.times}\t${one.now === null ? '' : readablePause(one.now)}`
			),
			'',
			`${COPY.report.work}\t${COPY.report.times}\t${COPY.report.total}\t${COPY.report.slowest}`,
			...health.work.map((kind) => `${kind.stage}\t${kind.runs}\t${kind.totalMs}\t${kind.worstMs}`),
			'',
			`${COPY.report.read}\t${COPY.report.most}\t${COPY.report.times}\t${COPY.report.total}`,
			...health.widest.map(
				(read) => `${read.read}\t${read.widestRows}\t${read.runs}\t${read.totalRows}`
			)
		];
		reportCopied = await copyText(lines.join('\n'));
		if (reportCopied) setTimeout(() => (reportCopied = false), COPIED_FOR);
	}
</script>

<div class="block" data-testid="keeping-up">
	<SectionHeading id={KEEPING_UP_ANCHOR}>{COPY.keepingUp.name}</SectionHeading>
	<div class="keeping-up">
		<p class="verdict" class:bad={waitingNow !== undefined} data-testid="keeping-up-verdict">
			{verdict}
		</p>
		{#if waitingNow}
			<p class="note">{COPY.keepingUp.busyHelp}</p>
		{/if}
		{#if unprotected}
			<div class="unprotected" data-testid="unprotected">
				<p class="verdict" class:bad={!unprotected.expected}>{unprotected.lead}</p>
				<ul class="note">
					{#each unprotected.reasons as one (one.why)}
						<li data-why={one.why}>{one.said}</li>
					{/each}
				</ul>
			</div>
		{/if}
		<Fold summary={COPY.keepingUp.details} id="performance.details">
			<div class="details-body">
				<table class="work" data-testid="keeping-up-readings">
					<thead>
						<tr>
							<th scope="col">{COPY.keepingUp.what}</th>
							<th scope="col">{COPY.keepingUp.longest}</th>
							<th scope="col">{COPY.keepingUp.timesHeading}</th>
							<th scope="col">{COPY.keepingUp.rightNow}</th>
						</tr>
					</thead>
					<tbody>
						{#each readings as one (one.kind)}
							<tr data-kind={one.kind}>
								<th scope="row">{one.name}</th>
								<td class:bad={one.longest >= NOTICEABLE_SECONDS}>{readablePause(one.longest)}</td>
								<td class:bad={one.times > 0}>{one.times.toLocaleString()}</td>
								<td class:bad={(one.now ?? 0) >= NOTICEABLE_SECONDS}>
									{#if one.now !== null}
										{one.now > 0 ? readablePause(one.now) : COPY.keepingUp.clear}
									{/if}
								</td>
							</tr>
						{/each}
					</tbody>
				</table>
				<p class="note">{COPY.keepingUp.explain}</p>
				{#if health.database}
					{#if !health.database.pointReadsInline}
						<p class="note" data-testid="point-reads-verdict">
							{COPY.keepingUp.slowLookups(
								roundedMicroseconds(health.database.pointReadMicroseconds)
							)}
						</p>
					{/if}
					{#if health.database.sweeping}
						<p class="note" data-testid="sweeping">
							{COPY.keepingUp.sweeping(health.database.sweeping)}
						</p>
					{/if}
					<p class="note">{COPY.keepingUp.connections(health.database.readers)}</p>
				{/if}
				{#if health.work.length > 0 || health.widest.length > 0}
					<div class="report" data-testid="bug-report">
						<SectionHeading level={3}>
							{COPY.report.name}
							{#snippet actions()}
								<Tooltip label={reportCopied ? COPY.report.copied : COPY.report.copy}>
									<Button
										tone="ghost"
										icon={reportCopied ? 'check' : 'content_copy'}
										aria-label={COPY.report.copyLabel}
										onclick={() => void copyReport()}
									/>
								</Tooltip>
							{/snippet}
						</SectionHeading>
						<p class="note">{COPY.report.lede}</p>
						{#if health.work.length > 0}
							<table class="work" data-testid="work-health">
								<thead>
									<tr>
										<th scope="col">{COPY.report.work}</th>
										<th scope="col">{COPY.report.times}</th>
										<th scope="col">{COPY.report.total}</th>
										<th scope="col">{COPY.report.slowest}</th>
									</tr>
								</thead>
								<tbody>
									{#each health.work as kind (kind.stage)}
										<tr>
											<th scope="row">{kind.stage}</th>
											<td>{kind.runs.toLocaleString()}</td>
											<td class:bad={kind.totalMs >= NOTICEABLE_SECONDS * 1000}>
												{readablePause(kind.totalMs / 1000)}
											</td>
											<td>{readablePause(kind.worstMs / 1000)}</td>
										</tr>
									{/each}
								</tbody>
							</table>
						{/if}
						{#if health.widest.length > 0}
							<table class="work" data-testid="widest-reads">
								<thead>
									<tr>
										<th scope="col">{COPY.report.read}</th>
										<th scope="col">{COPY.report.most}</th>
										<th scope="col">{COPY.report.times}</th>
										<th scope="col">{COPY.report.total}</th>
									</tr>
								</thead>
								<tbody>
									{#each health.widest as read (read.read)}
										<tr>
											<th scope="row" class="sql">{read.read}</th>
											<td class:bad={read.widestRows >= WIDE_READ_ROWS}>
												{read.widestRows.toLocaleString()}
											</td>
											<td>{read.runs.toLocaleString()}</td>
											<td>{read.totalRows.toLocaleString()}</td>
										</tr>
									{/each}
								</tbody>
							</table>
						{/if}
					</div>
				{/if}
			</div>
		</Fold>
	</div>
</div>

<style>
	.sql {
		font-family: var(--sift-font-mono, ui-monospace, monospace);
		font-weight: 400;
		word-break: break-word;
	}

	.work {
		width: 100%;
		border-collapse: collapse;
		font: var(--text-body-sm);
	}

	.work th,
	.work td {
		padding: var(--space-1) var(--space-2);
		text-align: end;
		border-block-end: 1px solid var(--border);
	}

	.work th[scope='col'] {
		color: var(--sift-ink-2);
		font-weight: 500;
	}

	.work th[scope='col']:first-child,
	.work th[scope='row'] {
		text-align: start;
	}

	.work th[scope='row'] {
		font-weight: 400;
	}

	.work td.bad {
		color: var(--sift-warn);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.work th[scope='row'] {
			overflow-wrap: anywhere;
		}
	}

	.note {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.keeping-up {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.block {
		margin-block-end: var(--space-8);
	}

	.unprotected {
		display: flex;
		flex-direction: column;
		gap: var(--space-1);
	}

	.unprotected ul {
		padding-inline-start: var(--space-5);
	}

	.verdict {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	.verdict.bad {
		color: var(--sift-warn);
	}

	/* quirk: Browsers draw a details element laid out as a flex box differently from one another */
	.details-body {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
	}

	.report {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin-block-start: var(--space-4);
	}
</style>
