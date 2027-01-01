<script lang="ts">
	import { onMount } from 'svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Loading from '$lib/components/common/Loading.svelte';
	import RowSkeleton from '$lib/components/common/RowSkeleton.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import SettingRow from './SettingRow.svelte';
	import PaneLede from './PaneLede.svelte';
	import { SettingsPanel } from './panel.svelte';
	import { COPY } from './Editing.search';

	const panel = new SettingsPanel();

	const GIF_KEYS = ['edit.gif_format'];
	const SIZE_KEYS = [
		'compress.target_small_mb',
		'compress.target_standard_mb',
		'compress.target_large_mb',
		'compress.target_very_large_mb'
	];

	const gifs = $derived(panel.pick(...GIF_KEYS));
	const sizes = $derived(panel.pick(...SIZE_KEYS));

	const lede = COPY.compressionHelp;

	onMount(() => {
		void panel.load();
	});
</script>

<PaneLede text={COPY.lede} />

{#if panel.loading}
	<Loading><RowSkeleton look="setting" rows={12} /></Loading>
{:else if panel.failed}
	<Problem failure={panel.failure} message={COPY.cannotLoad} />
{:else}
	<SettingGroup heading={COPY.gifs}>
		{#each gifs as entry (entry.key)}
			<SettingRow
				{entry}
				value={panel.value(entry.key)}
				onchange={(next) => panel.save(entry.key, next)}
			/>
		{/each}
	</SettingGroup>

	<SettingGroup heading={COPY.compression} help={lede}>
		{#each sizes as entry (entry.key)}
			<SettingRow
				{entry}
				value={panel.value(entry.key)}
				onchange={(next) => panel.save(entry.key, next)}
			/>
		{/each}
	</SettingGroup>
{/if}
