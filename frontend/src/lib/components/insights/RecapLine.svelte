<script lang="ts">
	import { onMount } from 'svelte';

	import Button from '$lib/components/common/Button.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { recapShelf } from '$lib/library/recaps.svelte';

	onMount(() => void recapShelf.load());

	const recap = $derived(recapShelf.announced);
</script>

{#if recap}
	<span class="line" data-stands-for-days>
		<a class="open" href="/insights/recaps/{encodeURIComponent(recap.id)}">
			{recap.title} is ready
		</a>
		<Tooltip label="Close">
			<Button
				tone="ghost"
				icon="close"
				aria-label="Close"
				onclick={() => void recapShelf.dismiss(recap.id)}
			/>
		</Tooltip>
	</span>
{/if}

<style>
	.line {
		display: inline-flex;
		align-items: center;
		gap: var(--space-1);
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.open {
		border-radius: var(--radius-sm);
		color: var(--sift-accent-text);
		text-decoration: underline;
		text-decoration-color: transparent;
		text-underline-offset: 3px;
		transition:
			color var(--dur-instant) var(--ease),
			text-decoration-color var(--dur-instant) var(--ease);
	}

	.open:hover,
	.open:focus-visible {
		text-decoration-color: currentColor;
	}
</style>
