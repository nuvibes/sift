<script lang="ts">
	/* A benchmark going: how far, the time left counted down every second, and the press that
	   stops it (Skip on a first folder's wait; the Performance pane has its Cancel by its Run). */
	import { faultOr } from '$lib/api/fault';
	import { onDestroy } from 'svelte';
	import { api } from '$lib/api/client';
	import Button from '$lib/components/common/Button.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import { COPY, RUN_SECONDS } from './Performance.search';

	interface Props {
		/** The server's time left; null while it cannot say. */
		left: number | null | undefined;
		/** That it is the most the run can take, on a device never fully run. */
		most?: boolean;
		/** The answer `left` came with, so the same figure said again still sets the count. */
		read?: unknown;
		/** The benchmark job, which the press cancels. */
		jobId: string | null | undefined;
		stop: 'cancel' | 'skip';
		/** A bar of the run's time; off where the pane draws the rounds' own. */
		bar?: boolean;
		onstopped?: () => void;
	}

	let { left, most = false, read, jobId, stop, bar = true, onstopped }: Props = $props();

	/* Counted down by this tab's clock between answers; each answer sets it again, so it moves
	   up only by what the server corrects. */
	let endsAt = $state<number | null>(null);
	let now = $state(Date.now());
	let stopping = $state(false);
	let problem = $state<string | undefined>(undefined);

	$effect(() => {
		void read;
		const at = Date.now();
		now = at;
		endsAt = left === null || left === undefined ? null : at + left * 1000;
	});

	const tick = setInterval(() => (now = Date.now()), 1000);
	onDestroy(() => clearInterval(tick));

	/* Never none while the run goes: past the estimate it is still under a minute. */
	const seconds = $derived(endsAt === null ? null : Math.max(1, Math.ceil((endsAt - now) / 1000)));

	async function press(): Promise<void> {
		if (!jobId) return;
		stopping = true;
		problem = undefined;
		try {
			await api.post(`/jobs/${jobId}/cancel`);
			onstopped?.();
		} catch (error) {
			problem = faultOr(error, COPY.measure.cannotCancel);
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
				<p class="said" data-testid="benchmark-left">{COPY.measure.left(seconds, most)}</p>
			{/if}
		</div>
		{#if jobId}
			<Button tone="secondary" busy={stopping} disabled={stopping} onclick={() => void press()}>
				{stop === 'skip' ? COPY.measure.skip : COPY.measure.cancel}
			</Button>
		{/if}
	</div>
	{#if bar}
		<p class="said" data-testid="benchmark-left">{COPY.measure.left(seconds, most)}</p>
	{/if}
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
