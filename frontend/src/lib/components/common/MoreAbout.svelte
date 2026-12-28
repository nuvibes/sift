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
	/* WHY NOT BITS-UI: `<details>` is the site's disclosure and it is already right: open or
	closed, on the keyboard, in the accessibility tree and found by find-in-page. */

	/* Reference material folded away under "More about this", or about the thing by name. A setting's
	   own is, on a phone, an info press at its row's end, opening a sheet of the same words. */
	import type { Snippet } from 'svelte';
	import Button from './Button.svelte';
	import Modal from './Modal.svelte';
	import Tooltip from './Tooltip.svelte';
	import { phoneWidth } from './phone-width.svelte';

	interface Props {
		/** What there is more to read about, where no heading beside it says so. */
		about?: string;
		/** A plain sentence, for the common case. */
		text?: string;
		/** The name of the setting whose row this ends: the title of a phone's sheet. */
		row?: () => string;
		/** Or markup, where the folded part has a link or a code span in it. */
		children?: Snippet;
	}

	let { about = 'this', text, row, children }: Props = $props();

	const words = $derived(`More about ${about}`);
	let open = $state(false);
	/* Read as it opens: a row's name can be markup, known once it is drawn. */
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

	/* A note after it stands as far below as this stands under what came before. */
	.more + :global(.note) {
		margin-block-start: var(--space-2);
	}

	summary {
		cursor: pointer;
		color: var(--sift-ink-2);
		border-radius: var(--radius-sm);
		text-decoration: underline;
		/* Underlined only on hover, from transparent (`check_hover_answers.js`). */
		text-decoration-color: transparent;
		text-underline-offset: 3px;
		/* On the resting rule, so it steps both ways. */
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

	/* A finger's height on a phone, the padding given back as margin; open, what follows is clear. */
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
