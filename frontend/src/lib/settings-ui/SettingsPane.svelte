<script lang="ts">
	import Empty from '$lib/components/common/Empty.svelte';
	import { session } from '$lib/shell/session.svelte';
	import JobsScreen from '$lib/jobs/JobsScreen.svelte';
	import LibraryScreen from '$lib/library/LibraryScreen.svelte';
	import Users from './Users.svelte';
	import Appearance from './Appearance.svelte';
	import General from './General.svelte';
	import Backup from './Backup.svelte';
	import Editing from './Editing.svelte';
	import DownloadsSection from './DownloadsSection.svelte';
	import Swaps from './Swaps.svelte';
	import Faces from './Faces.svelte';
	import Sites from './Sites.svelte';
	import Semantic from './Semantic.svelte';
	import Watermarks from './Watermarks.svelte';
	import Music from './Music.svelte';
	import GetToKnow from './GetToKnow.svelte';
	import Insights from './Insights.svelte';
	import Maintenance from './Maintenance.svelte';
	import Performance from './Performance.svelte';
	import Playback from './Playback.svelte';
	import StashBoxesPane from './StashBoxesPane.svelte';
	import Privacy from './Privacy.svelte';
	import Shortcuts from './Shortcuts.svelte';
	import Profile from './Profile.svelte';
	import Updates from './Updates.svelte';
	import Documentation from './Documentation.svelte';
	import DrilldownPage from './DrilldownPage.svelte';
	import SettingsTitle from './SettingsTitle.svelte';
	import { drilldown } from './drilldown.svelte';
	import { labelFor, sectionFor, settledSection, SETTINGS_SECTIONS } from './sections';
	import { sectionPlace } from './settings-path';

	let { section }: { section: string } = $props();

	const showing = $derived(settledSection(section));

	const mayOpen = $derived(
		SETTINGS_SECTIONS.some((one) => one.id === showing && (!one.admin || session.isAdmin))
	);

	const here = $derived(sectionFor(section));

	sectionPlace(() => here?.label ?? labelFor(section));

	$effect(() => {
		void showing;
		drilldown.close();
	});
</script>

<!-- DRESSED BY: .section-stack (SectionHeading reads it; it draws nothing itself) -->
<div
	class="section-body section-stack"
	class:away={drilldown.title !== null}
	data-section={showing}
	data-layout={mayOpen ? here?.layout : undefined}
>
	{#if !mayOpen}
		<Empty scope="page" icon="lock" title={labelFor(section)}>
			Only admins can open this page.
		</Empty>
	{:else}
		<SettingsTitle label={here?.label ?? labelFor(section)} icon={here?.icon} />
		{#if showing === 'library'}
			<LibraryScreen />
		{:else if showing === 'tasks'}
			<JobsScreen />
		{:else if showing === 'downloads'}
			<DownloadsSection />
		{:else if showing === 'swaps'}
			<Swaps />
		{:else if showing === 'sites'}
			<Sites />
		{:else if showing === 'stash-boxes'}
			<StashBoxesPane />
		{:else if showing === 'editing'}
			<Editing />
		{:else if showing === 'performance'}
			<Performance />
		{:else if showing === 'playback'}
			<Playback />
		{:else if showing === 'shortcuts'}
			<Shortcuts />
		{:else if showing === 'maintenance'}
			<Maintenance />
		{:else if showing === 'privacy'}
			<Privacy />
		{:else if showing === 'faces'}
			<Faces />
		{:else if showing === 'semantic'}
			<Semantic />
		{:else if showing === 'watermarks'}
			<Watermarks />
		{:else if showing === 'music'}
			<Music />
		{:else if showing === 'backup'}
			<Backup />
		{:else if showing === 'updates'}
			<Updates />
		{:else if showing === 'documentation'}
			<Documentation />
		{:else if showing === 'users'}
			<Users />
		{:else if showing === 'profile'}
			<Profile />
		{:else if showing === 'get-to-know'}
			<GetToKnow />
		{:else if showing === 'insights'}
			<Insights />
		{:else if showing === 'appearance'}
			<Appearance />
		{:else if showing === 'general'}
			<General />
		{:else}
			<Empty scope="block">This page doesn't have any settings yet.</Empty>
		{/if}
	{/if}
</div>

<DrilldownPage behind={labelFor(section)} />

<style>
	.section-body.away {
		display: none;
	}

	:global(:is(.section-body, .sub-page):not([data-layout='table'])) {
		max-inline-size: var(--settings-measure);
		margin-inline: auto;
	}

	:global(:where(.section-body, .sub-page) p) {
		max-inline-size: var(--reading-measure);
	}
</style>
