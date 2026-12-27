<script lang="ts">
	/* "Recording — Stop" in the top bar while a recording runs, so it can be stopped from any page.
	 * NOT ON THE GALLERY: a singleton the top bar draws only while a recording runs. */
	import { page } from '$app/state';
	import { Button } from '$lib/components/common';
	import { COPY, SEARCHABLE, VERDICT_KEY } from '$lib/settings-ui/Recorder.search';
	import { openSettings, showSettingsSection } from '$lib/settings-ui/settings-view';
	import { toasts } from '$lib/shell/toasts.svelte';
	import { onMount } from 'svelte';
	import { recorder } from './recording.svelte';

	onMount(() => void recorder.resume());

	/* Stop is pressed to read the verdict, so the press ends on it, whatever page it was made on. */
	async function stop() {
		await recorder.stop();
		if (recorder.failed)
			return void toasts.show(COPY.cannotStart, { tone: 'error', failure: recorder.failure });
		if (recorder.shown === null) return;
		const [{ section, show }] = SEARCHABLE;
		if (page.state.settings) showSettingsSection(section, VERDICT_KEY, show);
		else openSettings(section, VERDICT_KEY, show);
	}
</script>

{#if recorder.running}
	<span class="mark" role="status">
		<span class="dot" aria-hidden="true"></span>
		{COPY.recording} —
		<Button
			tone="secondary"
			aria-label={COPY.markLabel}
			busy={recorder.busy}
			onclick={() => void stop()}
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
