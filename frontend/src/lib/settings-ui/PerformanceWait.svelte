<script lang="ts">
	import { faultOr } from '$lib/api/fault';
	import { onDestroy } from 'svelte';
	import { api } from '$lib/api/client';
	import Button from '$lib/components/common/Button.svelte';
	import ProgressBar from '$lib/components/common/ProgressBar.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import { COPY, RUN_SECONDS } from './Performance.search';

	interface Props {
		left: number | null | undefined;
		most?: boolean;
		read?: unknown;
		jobId: string | null | undefined;
		stop: 'cancel' | 'skip';
		bar?: boolean;
		onstopped?: () => void;
	}

	let { left, most = false, read, jobId, stop, bar = true, onstopped }: Props = $props();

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
