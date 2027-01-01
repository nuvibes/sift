<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'SectionHeading',
		category: 'primitive',
		role: 'the heading over one group of a page, with a hairline above every group after the first',
		basis: 'composes:Separator',
		states: [
			'first of its page',
			'after another group',
			'with actions beside it',
			'band',
			'a link onwards'
		]
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is nothing to behave. */

	import type { Snippet } from 'svelte';

	import Separator from './Separator.svelte';
	import Tooltip from './Tooltip.svelte';
	import PathCopy from '$lib/settings-ui/PathCopy.svelte';

	interface Props {
		children: Snippet;
		id?: string;
		level?: 1 | 2 | 3;
		actions?: Snippet;
		leading?: Snippet;
		band?: boolean;
		ruled?: boolean;
		href?: string;
		onclick?: (event: MouseEvent) => void;
		tip?: string;
	}

	let {
		children,
		id,
		level,
		actions,
		leading,
		band = false,
		ruled = true,
		href,
		onclick,
		tip
	}: Props = $props();
	const outline = $derived(level ?? (band ? 3 : 2));

	let words = $state<HTMLElement | null>(null);
	const said = () => words?.textContent?.trim() ?? '';
</script>

{#snippet link()}
	<a class="heading-link" {href} {onclick}>{@render children()}</a>
{/snippet}

{#snippet wording()}
	{#if href && tip}
		<Tooltip label={tip}>{@render link()}</Tooltip>
	{:else if href}
		{@render link()}
	{:else}
		{@render children()}
	{/if}
{/snippet}

<div class="section-heading" class:band>
	{#if !band && ruled}<Separator class="section-rule" />{/if}
	<div class="heading-line path-host">
		<PathCopy name={said} heading />
		{#if leading}
			<span class="leading">{@render leading()}</span>
		{/if}
		{#if outline === 1}
			<h1 {id} bind:this={words}>{@render wording()}</h1>
		{:else if outline === 3}
			<h3 {id} bind:this={words}>{@render wording()}</h3>
		{:else}
			<h2 {id} bind:this={words}>{@render wording()}</h2>
		{/if}
		{#if actions}
			<span class="actions">{@render actions()}</span>
		{/if}
	</div>
</div>

<style>
	.section-heading {
		margin-block-end: var(--space-2);
	}

	.heading-line {
		position: relative;
		display: flex;
		align-items: center;
		gap: var(--space-2);
	}

	h1,
	h2,
	h3 {
		margin: 0;
		font: var(--text-h2);
		letter-spacing: var(--tracking-h2);
		color: var(--sift-ink);
		text-wrap: balance;
		overflow-wrap: anywhere;
	}

	h3 {
		font: var(--text-h3);
	}

	.section-heading.band {
		margin-block-end: 0;
	}

	.band h2,
	.band h3 {
		font: var(--text-body-sm);
		font-weight: 600;
		letter-spacing: normal;
		color: var(--sift-ink-2);
	}

	.heading-link {
		color: inherit;
		text-decoration: none;
	}

	.heading-link:hover,
	.heading-link:focus-visible {
		text-decoration: underline;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.heading-link {
			position: relative;
		}

		.heading-link::after {
			content: '';
			position: absolute;
			inset-block: min(0px, calc((100% - var(--touch-target)) / 2));
			inset-inline: min(0px, calc((100% - var(--touch-target)) / 2));
		}
	}

	.actions,
	.leading {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
	}

	.actions {
		block-size: 1lh;
		font: var(--text-h2);
	}

	.heading-line:has(> .actions) {
		align-items: flex-start;
		padding-block-end: var(--space-2);
	}

	.section-heading :global(.separator.section-rule) {
		display: none;
		margin-block: var(--space-6) var(--space-4);
	}

	:global(
			.section-stack
				:is(.section-heading:not(.band), .ruled-row, :has(.section-heading:not(.band), .ruled-row))
		)
		~ .section-heading:not(
			:global(.section-heading:not(.band) + *),
			:global(.section-heading:not(.band) + * > :first-child)
		)
		:global(.separator.section-rule),
	:global(
			.section-stack
				:is(.section-heading:not(.band), .ruled-row, :has(.section-heading:not(.band), .ruled-row))
				~ *
		)
		.section-heading:not(
			:global(.section-heading:not(.band) + *),
			:global(.section-heading:not(.band) + * > :first-child)
		)
		:global(.separator.section-rule) {
		display: block;
	}

	.path-host {
		position: relative;
	}
</style>
