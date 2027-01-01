<script lang="ts">
	import { onMount } from 'svelte';
	import { tellShell } from '$lib/desktop/shell-log-detail';
	import SettingGroup from './SettingGroup.svelte';
	import SettingsList, { type SettingBlock } from './SettingsList.svelte';
	import ApplicationLog from './ApplicationLog.svelte';
	import Recorder from './Recorder.svelte';
	import { SettingsPanel } from './panel.svelte';
	import { COPY } from './Logs.search';

	const LOG_SETTINGS: SettingBlock[] = [
		{ keys: ['logs.detail', 'logs.keep_mb', 'logs.hide_personal', 'download.verbose'] }
	];

	const panel = new SettingsPanel();

	onMount(() => {
		void panel.load();
	});

	$effect(() => {
		tellShell(panel.value('logs.detail'), panel.value('logs.hide_personal'));
	});
</script>

<SettingGroup id="activity.log" heading={COPY.heading} help={COPY.help}>
	<ApplicationLog />
</SettingGroup>

<Recorder />

<SettingGroup id="activity.log.settings" heading={COPY.settings}>
	<SettingsList {panel} blocks={LOG_SETTINGS} />
</SettingGroup>
