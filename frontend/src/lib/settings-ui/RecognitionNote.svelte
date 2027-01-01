<script lang="ts">
	import type { Snippet } from 'svelte';
	import Note from '$lib/components/common/Note.svelte';

	interface Props {
		status: string;
		ready?: boolean;
		caution?: boolean;
		children?: Snippet;
	}

	let { status, ready = false, caution = false, children }: Props = $props();
</script>

<div class="recognition-note">
	<Note tone={caution ? 'caution' : 'info'} icon={ready ? 'check_circle' : undefined}>
		<span class="status">{status}</span>
	</Note>
	{#if children}
		<div class="more">{@render children()}</div>
	{/if}
</div>

<style>
	.recognition-note {
		max-width: var(--reading-measure);
		margin: 0 0 var(--space-3);
		padding: var(--space-3);
		border-radius: var(--radius-md);
		background: var(--sift-surface-2);
	}

	.status {
		font: var(--text-body-sm);
	}

	.more {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-start: var(--space-2);
		padding-inline-start: calc(16px + var(--space-2));
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.more:not(:has(*)) {
		display: none;
	}

	.more :global(p) {
		margin: 0;
	}
</style>
