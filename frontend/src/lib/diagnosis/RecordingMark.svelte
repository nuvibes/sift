<script lang="ts">
	/* "Recording — Stop" in the top bar while a recording runs, so it can be stopped from any page.
	 * NOT ON THE GALLERY: a singleton the top bar draws only while a recording runs. */
	import { Button } from '$lib/components/common';
	import { COPY } from '$lib/settings-ui/Recorder.search';
	import { onMount } from 'svelte';
	import { recorder } from './recording.svelte';

	onMount(() => void recorder.resume());
</script>

{#if recorder.running}
	<span class="mark" role="status">
		<span class="dot" aria-hidden="true"></span>
		{COPY.recording} —
		<Button
			tone="secondary"
			size="small"
			aria-label={COPY.markLabel}
			busy={recorder.busy}
			onclick={() => void recorder.stop()}
		>
			{COPY.stop}
		</Button>
	</span>
{/if}

<style>
	.mark {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
		white-space: nowrap;
	}

	.dot {
		inline-size: var(--space-2);
		block-size: var(--space-2);
		border-radius: var(--radius-full);
		background: var(--sift-bad);
	}
</style>
