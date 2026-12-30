<script lang="ts">
	/* A first folder's wait for the benchmark, on the wall that holds it: how far the run is, and
	   Skip, which imports the folder now on the usual settings. */
	import { onDestroy, onMount } from 'svelte';
	import { fetchSelfTest, POLL_MS, type SelfTest } from '$lib/shell/selftest';
	import PerformanceWait from './PerformanceWait.svelte';

	let read = $state<SelfTest | null>(null);
	let timer: ReturnType<typeof setInterval> | null = null;

	async function look(): Promise<void> {
		try {
			read = await fetchSelfTest();
		} catch {
			// The next poll asks again.
		}
	}

	onMount(() => {
		void look();
		timer = setInterval(() => void look(), POLL_MS);
	});
	onDestroy(() => {
		if (timer !== null) clearInterval(timer);
	});
</script>

{#if read?.running}
	<PerformanceWait
		left={read.seconds_left}
		most={!read.whole_timed}
		{read}
		jobId={read.job_id}
		stop="skip"
		onstopped={() => void look()}
	/>
{/if}
