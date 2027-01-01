<script lang="ts">
	import type { Crumb } from '$lib/components/common/Breadcrumbs.svelte';
	import RecapHeads from '$lib/components/insights/RecapHeads.svelte';
	import PageFrame from '$lib/components/shell/PageFrame.svelte';
	import PageHeader from '$lib/components/shell/PageHeader.svelte';

	const crumbs: Crumb[] = [{ label: 'Insights', href: '/insights' }, { label: 'Recaps' }];
</script>

<svelte:head><title>Recaps</title></svelte:head>

<PageFrame {crumbs}>
	{#snippet header()}
		<PageHeader title="Recaps" />
	{/snippet}

	<div class="recaps">
		<RecapHeads scope="page" />
	</div>
</PageFrame>

<style>
	.recaps {
		max-inline-size: var(--page-measure);
	}
</style>
