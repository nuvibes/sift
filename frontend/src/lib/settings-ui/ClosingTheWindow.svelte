<script lang="ts">
	import { onMount } from 'svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import { bridge } from '$lib/bridge';
	import SettingGroup from './SettingGroup.svelte';
	import { KEEP_RUNNING } from './ClosingTheWindow.search';

	let keeping = $state<boolean | null>(null);

	const offered = bridge.canKeepRunningWhenClosed();

	onMount(() => {
		if (offered) void bridge.keepRunningWhenClosed().then((answer) => (keeping = answer));
	});

	async function setIt(on: boolean) {
		keeping = on;
		keeping = await bridge.setKeepRunningWhenClosed(on);
	}
</script>

{#if offered && keeping !== null}
	<SettingGroup
		id="general.closing_the_window"
		heading="Closing the window"
		help="Choose what happens when you close Sift's window."
	/>

	<LabelledRow
		label={KEEP_RUNNING.name}
		help="Sift stays open in the notification area. Right-click its icon to open or quit Sift."
		disclosure="If you turn this off, closing the window quits Sift."
	>
		<Switch
			label={KEEP_RUNNING.name}
			checked={keeping}
			onCheckedChange={(on: boolean) => void setIt(on)}
		/>
	</LabelledRow>
{/if}
