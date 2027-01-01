<script lang="ts">
	import type { Snippet } from 'svelte';

	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import SectionHeading from '$lib/components/common/SectionHeading.svelte';
	import { groupPlace } from './settings-path';

	interface Props {
		heading?: string;
		help?: string;
		more?: string;
		children?: Snippet;
		id?: string;
		choices?: boolean;
	}

	let { heading, help, more, children, id, choices = false }: Props = $props();

	groupPlace(() => heading);
</script>

<section class="group" class:continues={!heading} id={heading ? undefined : id}>
	{#if heading}<SectionHeading {id}>{heading}</SectionHeading>{/if}
	{#if help}<p class="lede">{help}</p>{/if}
	{#if more}<div class="more"><MoreAbout text={more} row={() => heading ?? ''} /></div>{/if}
	{#if children}
		<!-- DRESSED BY: .choices (LabelledRow draws no line between the rows of a group of choices) -->
		<div class="rows" class:choices>
			{@render children()}
		</div>
	{/if}
</section>

<style>
	.group {
		margin-block-end: var(--space-8);
	}

	.group:not(:has(.rows)) {
		margin-block-end: var(--space-4);
	}

	.lede {
		margin: 0 0 var(--space-2);
		max-width: var(--reading-measure);
		line-height: 1.5;
	}

	.more {
		margin-block-end: var(--space-3);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.group:has(> .lede + .more) {
			display: grid;
			grid-template-columns: minmax(0, 1fr) auto;
			column-gap: var(--space-4);
		}

		.group:has(> .lede + .more) > :global(*) {
			grid-column: 1 / -1;
		}

		.group > .lede:has(+ .more) {
			grid-column: 1;
		}

		.group > .lede + .more {
			grid-column: 2;
			margin-block: calc(-1 * var(--space-3)) 0;
			margin-inline-end: calc(-1 * var(--space-3));
		}
	}

	.rows {
		display: flow-root;
	}

	.rows > :global(.row:first-child) {
		padding-block-start: var(--space-2);
	}

	:global(.group:has(> .rows)) + .group.continues {
		margin-block-start: calc(-1 * var(--space-8));
	}

	:global(.group:has(.ruled-row)) + .group.continues > .rows > :global(.row:first-child) {
		border-block-start: 1px solid var(--sift-line);
		padding-block-start: var(--space-4);
	}
</style>
