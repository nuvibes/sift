<script lang="ts">
	/* Backup and restore on a phone, where it is read only: when a backup is saved, where, and the
	   newest there is. */
	import { onMount } from 'svelte';
	import { Empty, Problem, Skeleton } from '$lib/components/common';
	import { taskList } from '$lib/jobs/tasks.svelte';
	import { settingChanges, whenChanged } from '$lib/library/changes.svelte';
	import { onRecord } from '$lib/shell/when';
	import { COPY } from './Backup.search';
	import { backup } from './backup-state.svelte';
	import Readings from './Readings.svelte';

	onMount(() => {
		void backup.load();
		void taskList.ensure();
	});
	whenChanged(settingChanges, () => void backup.load());

	const rows = $derived.by(() => {
		const task = taskList.row('backup');
		const chosen = task?.whens.find((one) => one.value === task.when);
		const newest = backup.keeping?.kept[0];
		return [
			...(chosen
				? [{ name: COPY.when, value: taskList.whenLabel(chosen.value, chosen.label) }]
				: []),
			{ name: COPY.folder, value: backup.folder || COPY.folderEmpty },
			...(newest ? [{ name: COPY.newest, value: onRecord(newest.taken_at) }] : [])
		];
	});
</script>

<p class="lede">{COPY.lede[0]}<strong>{COPY.lede[1]}</strong>{COPY.lede[2]}</p>
{#if backup.loaded}
	<Readings {rows} />
	{#if backup.keeping?.readable && backup.keeping.kept.length === 0}<Empty scope="block">
			{COPY.kept.none}
		</Empty>{/if}
{:else if backup.loading}
	<Skeleton lines={3} />
{:else}
	<Problem failure={backup.failure} message={COPY.notLoaded} />
{/if}

<style>
	.lede {
		margin: 0;
	}
</style>
