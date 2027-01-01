<script lang="ts">
	import { onMount } from 'svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { taskList } from '$lib/jobs/tasks.svelte';
	import {
		hoverSaid,
		lineSaid,
		runWords,
		sayRun,
		type RunOnRecord,
		type RunWords
	} from './last-run';

	interface Props {
		task?: string;
		run?: RunOnRecord | null;
		words?: RunWords;
	}

	let { task, run, words = runWords() }: Props = $props();

	let now = $state(Math.floor(Date.now() / 1000));

	onMount(() => {
		if (task) void taskList.ensure();
		const tick = setInterval(() => (now = Math.floor(Date.now() / 1000)), 30_000);
		return () => clearInterval(tick);
	});

	const shown = $derived<RunOnRecord | null>(
		task ? (taskList.row(task)?.last ?? null) : (run ?? null)
	);
</script>

{#if shown}
	{@const own = lineSaid(shown)}
	<Tooltip label={hoverSaid(shown)}>
		<span>{sayRun(shown, words, now)}</span>
	</Tooltip>{#if own}{' '}{own}{/if}
{/if}
