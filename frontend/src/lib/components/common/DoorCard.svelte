<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'DoorCard',
		category: 'surface',
		role: 'a centered box on an otherwise empty page, for a screen that is one step',
		basis: 'own',
		states: ['default']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* NOT ON THE GALLERY: it fills the window. */
	/* WHY NOT BITS-UI: bits-ui has no page-level card. */
	import type { Snippet } from 'svelte';

	import Logo from '$lib/components/Logo.svelte';

	interface Props {
		heading: string;
		drawHeading?: boolean;
		explain?: string | null;
		centred?: boolean;
		pinned?: boolean;
		children: Snippet;
		onsubmit?: (event: SubmitEvent) => void;
		element?: HTMLElement | null;
	}

	let {
		heading,
		explain,
		children,
		onsubmit,
		drawHeading = true,
		centred = false,
		pinned = false,
		element = $bindable(null)
	}: Props = $props();
</script>

<main class="page" class:pinned>
	{#if onsubmit}
		<form class="card" class:centred bind:this={element} {onsubmit}>
			{@render inside()}
		</form>
	{:else}
		<div class="card" class:centred bind:this={element}>
			{@render inside()}
		</div>
	{/if}
</main>

{#snippet inside()}
	<Logo variant="lockup" height={32} />

	<h1 class:unseen={!drawHeading}>{heading}</h1>
	{#if explain}
		<p class="explain">{explain}</p>
	{/if}

	{@render children()}
{/snippet}

<style>
	.page {
		display: grid;
		place-items: center;

		min-height: var(--door-height, 100dvh);
		padding: var(--space-4);
		padding-block-start: calc(var(--window-chrome) + var(--space-4));
		background: var(--sift-bg);
	}

	.card {
		display: flex;
		flex-direction: column;
		gap: var(--space-4);
		width: 100%;
		max-width: 380px;
		padding: var(--space-4) var(--space-8) var(--space-8);
		border-radius: var(--radius-xl);
		background: var(--sift-surface-1);
		border: 1px solid var(--sift-line);
		box-shadow: var(--elev-3);
	}

	.card :global(.logo) {
		align-self: center;
	}

	.card > :global(button) {
		align-self: center;
	}

	h1 {
		margin: 0;
		font: var(--text-h2);
		letter-spacing: var(--tracking-h2);
		color: var(--sift-ink);
		overflow-wrap: anywhere;
	}

	.centred {
		text-align: center;
	}

	.centred :global(.field .label) {
		text-align: center;
	}

	.centred :global(.rules) {
		inline-size: fit-content;
		margin-inline: auto;
		text-align: start;
	}

	.centred :global(.note) {
		justify-content: center;
		text-align: start;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.page.pinned {
			align-items: start;
			padding-block-start: calc(var(--window-chrome) + var(--safe-top) + var(--space-4));
		}

		.pinned > .card > :global(button[type='submit']) {
			position: sticky;
			z-index: 1;
			inset-block-end: calc(var(--space-4) + var(--safe-bottom));
		}

		.pinned > .card :global(input) {
			scroll-margin-block-end: calc(2 * var(--touch-target) + var(--space-8));
		}
	}

	.explain {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}
</style>
