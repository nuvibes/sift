<script lang="ts">
	import BackButton from '$lib/components/common/BackButton.svelte';
	import { drilldown } from './drilldown.svelte';
	import SettingsTitle from './SettingsTitle.svelte';
	import { pagePlace } from './settings-path';

	interface Props {
		behind: string;
	}

	let { behind }: Props = $props();

	let top = $state<HTMLElement | null>(null);

	pagePlace(() => [drilldown.title ?? undefined, drilldown.door ?? undefined]);

	$effect(() => {
		if (drilldown.title === null) return;
		// quirk: jsdom has no scrollIntoView at all, so calling it throws
		if (typeof top?.scrollIntoView === 'function') {
			top.scrollIntoView({ block: 'start', behavior: 'auto' });
		}
	});
</script>

<!-- DRESSED BY: .section-stack (SectionHeading reads it; it draws nothing itself) -->
{#if drilldown.title !== null && drilldown.body}
	<div class="sub-page section-stack" bind:this={top}>
		<BackButton label={behind} onback={() => drilldown.close()} />
		<div class="title-slot">
			<SettingsTitle label={drilldown.title} />
		</div>
		{@render drilldown.body()}
	</div>
{/if}

<style>
	.sub-page {
		display: block;
	}

	.title-slot {
		margin-block-start: var(--space-3);
	}
</style>
