<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'MoreAbout',
		category: 'composition',
		role: 'reference material folded away under a line, found by find-in-page',
		basis: 'site:<details>',
		states: ['shut', 'open', "a phone's press at a row's end"]
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: `<details>` is the site's disclosure and it is already right: open or closed, on the keyboard, in the accessibility tree and found by find-in-page. */

	import type { Snippet } from 'svelte';
	import Button from './Button.svelte';
	import Modal from './Modal.svelte';
	import Tooltip from './Tooltip.svelte';
	import { phoneWidth } from './phone-width.svelte';

	interface Props {
		about?: string;
		text?: string;
		row?: () => string;
		children?: Snippet;
	}

	let { about = 'this', text, row, children }: Props = $props();

	const words = $derived(`More about ${about}`);
	let open = $state(false);
	let heading = $state('');

	function show(): void {
		heading = row?.() || words;
		open = true;
	}
</script>

{#if row && phoneWidth.yes}
	<Tooltip label={words}>
		<Button tone="ghost" icon="info" aria-label={words} aria-haspopup="dialog" onclick={show} />
	</Tooltip>
	<Modal bind:open title={heading}>
		<div class="said">{@render said()}</div>
	</Modal>
{:else}
	<details class="more">
		<summary>{words}</summary>
		{@render said()}
	</details>
{/if}

{#snippet said()}
	{#if children}{@render children()}{:else}<p>{text}</p>{/if}
{/snippet}

<style>
	.more {
		margin-block-start: var(--space-2);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.more + :global(.note) {
		margin-block-start: var(--space-2);
	}

	summary {
		cursor: pointer;
		color: var(--sift-ink-2);
		border-radius: var(--radius-sm);
		text-decoration: underline;
		text-decoration-color: transparent;
		text-underline-offset: 3px;
		transition:
			color var(--dur-instant) var(--ease),
			text-decoration-color var(--dur-instant) var(--ease);
	}

	@media (hover: hover) {
		summary:hover {
			color: var(--hover-ink);
			text-decoration-color: currentColor;
		}
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		summary {
			padding-block: calc((var(--touch-target) - 1lh) / 2);
			margin-block: calc((1lh - var(--touch-target)) / 2);
		}

		.more[open] > summary {
			margin-block-end: 0;
		}
	}

	.said {
		font: var(--text-body);
		color: var(--sift-ink-2);
	}

	:is(.more, .said) :global(p) {
		margin: var(--space-2) 0 0;
		max-width: var(--reading-measure);
		line-height: 1.5;
	}
</style>
