<script lang="ts">
	/* A benchmark going: how far, the time left counted down every second, what helps it, and
	   the press that stops it (Cancel on the Performance pane, Skip on a first folder's wait). */
	import { onDestroy } from 'svelte';
	import { api } from '$lib/api/client';
	import Button from '$lib/components/common/Button.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import { COPY, RUN_SECONDS } from './Performance.search';

	interface Props {
		/** The server's seconds to the run's fixed end; null while it waits to start. */
		left: number | null | undefined;
		/** The benchmark job, which the press cancels. */
		jobId: string | null | undefined;
		stop: 'cancel' | 'skip';
		/** A bar of the run's time; off where the pane draws the rounds' own. */
		bar?: boolean;
		onstopped?: () => void;
	}

	let { left, jobId, stop, bar = true, onstopped }: Props = $props();

	/* The end as this tab reads it: only ever earlier, so the count never climbs. */
	let endsAt = $state<number | null>(null);
	let now = $state(Date.now());
	let stopping = $state(false);
	let problem = $state<string | undefined>(undefined);

	$effect(() => {
		if (left === null || left === undefined) return;
		now = Date.now();
		const told = now + left * 1000;
		endsAt = endsAt === null ? told : Math.min(endsAt, told);
	});

	const tick = setInterval(() => (now = Date.now()), 1000);
	onDestroy(() => clearInterval(tick));

	const seconds = $derived(endsAt === null ? null : Math.max(0, Math.ceil((endsAt - now) / 1000)));

	async function press(): Promise<void> {
		if (!jobId) return;
		stopping = true;
		problem = undefined;
		try {
			await api.post(`/jobs/${jobId}/cancel`);
			onstopped?.();
		} catch {
			problem = COPY.measure.cannotCancel;
		} finally {
			stopping = false;
		}
	}
</script>

<div class="wait" data-testid="benchmark-wait">
	<div class="row">
		<div class="bar">
			{#if bar}
				<ProgressBar
					value={seconds === null ? null : RUN_SECONDS - Math.min(RUN_SECONDS, seconds)}
					max={RUN_SECONDS}
					label={COPY.measure.name}
				/>
			{:else}
				<p class="said" data-testid="benchmark-left">{COPY.measure.left(seconds)}</p>
			{/if}
		</div>
		{#if jobId}
			<Button tone="secondary" busy={stopping} disabled={stopping} onclick={() => void press()}>
				{stop === 'skip' ? COPY.measure.skip : COPY.measure.cancel}
			</Button>
		{/if}
	</div>
	{#if bar}
		<p class="said" data-testid="benchmark-left">{COPY.measure.left(seconds)}</p>
	{/if}
	<p class="said" data-testid="benchmark-quiet">{COPY.measure.quiet}</p>
	{#if stop === 'skip'}
		<p class="said">{COPY.measure.skipHelp}</p>
	{/if}
	<Problem message={problem} />
</div>

<style>
	.wait {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		max-inline-size: var(--reading-measure);
	}

	/* The bar at the start, the press at the end of its row. */
	.row {
		display: flex;
		align-items: center;
		gap: var(--space-3);
	}

	.bar {
		flex: 1;
	}

	.said {
		margin: 0;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}
</style>
