<script lang="ts">
	import Icon from '$lib/components/Icon.svelte';
	import type { IconName } from '$lib/design/icons';
	import PathCopy from './PathCopy.svelte';

	interface Props {
		label: string;
		icon?: IconName;
	}

	let { label, icon }: Props = $props();
</script>

<h1 class="settings-title path-host">
	<PathCopy />
	{#if icon}<Icon name={icon} size={20} />{/if}
	{label}
</h1>

<style>
	.settings-title {
		position: relative;
		display: flex;
		align-items: center;
		gap: var(--space-2);
		margin: 0 0 var(--space-4);
		font: var(--text-display);
		letter-spacing: var(--tracking-display);
		color: var(--sift-ink);
	}

	.settings-title :global(.icon) {
		color: var(--sift-accent-text);
	}
	.path-host {
		position: relative;
	}
</style>
