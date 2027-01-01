<script lang="ts">
	/* WHY NOT FRAMED: for the asset route's reason, and for a second one that is this route's own. */
	import { onMount } from 'svelte';
	import { replaceState } from '$app/navigation';
	import { page } from '$app/state';
	import Empty from '$lib/components/common/Empty.svelte';
	import { enterSettings } from '$lib/settings-ui/settings-view';
	import { session } from '$lib/shell/session.svelte';
	import {
		firstSectionFor,
		isKnownSection,
		sectionFor,
		settingsPath
	} from '$lib/settings-ui/sections';

	const section = $derived(page.params.section ?? firstSectionFor(session.isAdmin));
	const known = $derived(isKnownSection(section));
	const theirs = $derived(session.isAdmin || !sectionFor(section)?.admin);

	async function enterTheirs(first: string): Promise<void> {
		await replaceState(settingsPath({ section: first }), {});
		enterSettings(first);
	}

	onMount(() => {
		if (!known) return;
		if (!theirs) {
			void enterTheirs(firstSectionFor(false));
			return;
		}
		enterSettings(
			section,
			page.url.hash.slice(1) || undefined,
			page.url.searchParams.get('show') ?? undefined
		);
	});
</script>

<svelte:head><title>Settings</title></svelte:head>

{#if !known}
	<Empty scope="page" icon="settings">Sift couldn't find that settings page.</Empty>
{/if}
