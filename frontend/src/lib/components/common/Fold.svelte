<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Fold',
		category: 'composition',
		role: 'a part of a pane folded away under words that say what is behind them',
		basis: 'site:<details>; composes:SectionHeading,Button,Tooltip',
		states: [
			'shut',
			'open',
			'a section, open',
			'a section, shut',
			'a section leading onwards',
			'a section, its heading at weight 450'
		]
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: `<details>` is the site's disclosure and it is already right: open or closed, on the keyboard, in the accessibility tree and found by find-in-page. */

	import type { Snippet } from 'svelte';

	import Button from './Button.svelte';
	import SectionHeading from './SectionHeading.svelte';
	import Tooltip from './Tooltip.svelte';
	import { reveal } from '$lib/shell/motion.svelte';
	import { readStored, writeStored } from '$lib/shell/remembered.svelte';

	interface Props {
		summary: string;
		id?: string;
		section?: boolean;
		remember?: string;
		href?: string;
		tip?: string;
		tail?: string;
		onclick?: (event: MouseEvent) => void;
		open?: boolean;
		actions?: Snippet;
		leading?: Snippet;
		ontoggle?: (open: boolean) => void;
		weight?: 450 | 600;
		children: Snippet;
	}

	let {
		summary,
		id,
		section = false,
		remember,
		href,
		tip,
		tail,
		onclick,
		open: startsOpen = section,
		actions: more,
		leading: lead,
		ontoggle,
		weight = 600,
		children
	}: Props = $props();

	function opening(): boolean {
		const kept = remember ? readStored(remember) : null;
		return kept === null ? startsOpen : kept === 'yes';
	}

	let open = $state(opening());

	const uid = $props.id();
	const inside = `fold-${uid}`;

	function turn(next: boolean) {
		open = next;
		if (remember) writeStored(remember, next ? 'yes' : 'no');
		ontoggle?.(next);
	}
</script>

{#if section}
	<div
		class="fold section"
		class:onwards={href !== undefined}
		class:beside-control={weight === 450}
		{id}
	>
		{#if href}
			<SectionHeading band {href} {tip} {onclick}>
				{summary}{#if tail}<span class="tail">{tail}</span>{/if}
				{#snippet actions()}
					<Tooltip label={open ? 'Collapse' : 'Expand'}>
						<Button
							tone="ghost"
							icon={open ? 'expand_less' : 'expand_more'}
							aria-label={summary}
							aria-expanded={open}
							aria-controls={inside}
							onclick={() => turn(!open)}
						/>
					</Tooltip>
					{#if open && more}{@render more()}{/if}
				{/snippet}
			</SectionHeading>
		{:else}
			<SectionHeading band leading={open ? lead : undefined}>
				<Button
					tone="ghost"
					class="fold-press"
					trailing={open ? 'expand_less' : 'expand_more'}
					aria-expanded={open}
					aria-controls={inside}
					onclick={() => turn(!open)}
				>
					{summary}{#if tail}<span class="tail">{tail}</span>{/if}
				</Button>
				{#snippet actions()}
					{#if open && more}{@render more()}{/if}
				{/snippet}
			</SectionHeading>
		{/if}
		{#if open}
			<div class="inside" id={inside} transition:reveal>{@render children()}</div>
		{/if}
	</div>
{:else}
	<details class="fold" {id} bind:open>
		<summary
			onclick={(event) => {
				event.preventDefault();
				turn(!open);
			}}
		>
			{summary}
		</summary>
		<div class="inside">{@render children()}</div>
	</details>
{/if}

<style>
	.fold {
		margin-block: var(--space-3);
	}

	.fold > summary {
		inline-size: fit-content;
		cursor: pointer;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
		font-weight: 600;
		border-radius: var(--radius-sm);
		text-decoration: underline;
		text-decoration-color: transparent;
		text-underline-offset: 3px;
		transition:
			color var(--dur-instant) var(--ease),
			text-decoration-color var(--dur-instant) var(--ease);
	}

	@media (hover: hover) {
		.fold > summary:hover {
			color: var(--hover-ink);
			text-decoration-color: currentColor;
		}
	}

	.fold > summary:focus-visible {
		outline: none;
		box-shadow: var(--focus-ring);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.fold > summary {
			padding-block: calc((var(--touch-target) - 1lh) / 2);
			margin-block: calc((1lh - var(--touch-target)) / 2);
		}

		.fold[open] > summary {
			margin-block-end: 0;
		}
	}

	.inside {
		margin-block-start: var(--space-3);
	}

	.fold.section {
		margin-block: 0;
	}

	.section > .inside {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin-block-start: 0;
		padding-block-start: var(--space-2);
	}
	.section :global(.fold-press) {
		font: inherit;
		color: inherit;
	}

	.section :global(.heading-line) {
		display: grid;
		grid-template-columns: 1fr auto auto 1fr;
		column-gap: 0;
	}

	.section :global(.heading-line > h3) {
		grid-row: 1;
		grid-column: 2;
	}

	.section :global(.heading-line > .actions) {
		grid-row: 1;
		grid-column: 4;
		justify-self: end;
	}

	.section :global(.heading-line > .leading) {
		grid-row: 1;
		grid-column: 1;
		justify-self: start;
	}
	.section.onwards :global(.heading-line > .actions) {
		grid-column: 3;
		justify-self: start;
		margin-inline-start: var(--space-2);
	}

	.section.beside-control :global(.heading-line > h3) {
		font-weight: 450;
	}

	.section :global(.heading-link) {
		text-decoration: underline;
		text-underline-offset: 3px;
	}

	.section :global(.tail) {
		margin-inline-start: var(--space-2);
		font-weight: 400;
		color: var(--sift-ink-3);
	}
</style>
