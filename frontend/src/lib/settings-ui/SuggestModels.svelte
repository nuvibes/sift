<script lang="ts">
	/* Whether Browse suggests the one press that downloads every model: what Not now turns off. */
	import { onMount } from 'svelte';
	import SettingRow from './SettingRow.svelte';
	import { SettingsPanel } from './panel.svelte';

	const KEY = 'performance.suggest_models';
	const panel = new SettingsPanel();
	onMount(() => void panel.load());
	const entry = $derived(panel.entry(KEY));
</script>

{#if entry}
	<SettingRow {entry} value={panel.value(KEY)} onchange={(next) => panel.save(KEY, next)} />
{/if}
