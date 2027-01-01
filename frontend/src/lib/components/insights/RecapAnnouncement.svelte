<script lang="ts">
	import { onMount } from 'svelte';

	import Button from '$lib/components/common/Button.svelte';
	import Panel from '$lib/components/common/Panel.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { recapShelf } from '$lib/library/recaps.svelte';

	onMount(() => void recapShelf.load());

	const recap = $derived(recapShelf.announced);
</script>

{#if recap}
	<div data-live="sometimes">
		<Panel tone="raised" inset="sm" label="{recap.title}, ready to read">
			<div class="announcement">
				<a class="open" href="/insights/recaps/{encodeURIComponent(recap.id)}">
					<span class="words">
						{recap.title}
						<span class="ready">&middot; Ready to read</span>
					</span>
					{#if recap.span}
						<span class="span">{recap.span}</span>
					{/if}
				</a>
				<Tooltip label="Close">
					<Button
						tone="ghost"
						icon="close"
						aria-label="Close"
						onclick={() => void recapShelf.dismiss(recap.id)}
					/>
				</Tooltip>
			</div>
		</Panel>
	</div>
{/if}

<style>
	.announcement {
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	.open {
		display: flex;
		flex: 1;
		flex-wrap: wrap;
		align-items: center;
		gap: var(--space-2) var(--space-3);
		padding: var(--space-3) var(--space-4);
		border-radius: var(--radius-md);
		color: var(--sift-ink);
		text-decoration: none;
		transition: background-color var(--dur-instant) var(--ease);
	}

	.open:hover,
	.open:focus-visible {
		background-color: color-mix(in srgb, currentColor var(--layer-hover), transparent);
	}

	.words {
		font: var(--text-h2);
	}

	.ready {
		color: var(--sift-ink-2);
	}

	.span {
		font: var(--text-label);
		color: var(--sift-ink-3);
	}
</style>
