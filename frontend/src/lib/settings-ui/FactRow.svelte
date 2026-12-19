<script lang="ts">
	/* A row that states something, rather than one that holds a value or does a thing. */
	import type { Snippet } from 'svelte';

	import LabelledRow from '$lib/components/common/LabelledRow.svelte';

	interface Props {
		label: string;
		help?: string;
		/** What the help leaves out, under "More about this". */
		disclosure?: string;
		/** The fact, as text. Use the children snippet instead when it needs a link or emphasis. */
		fact?: string;
		/** The fact, as markup. Ignored when absent. */
		children?: Snippet;
		/** The fact under its label, the row's whole width: for a sentence rather than a value. */
		stacked?: boolean;
		/** A line under the help about what the fact means: the row's foot. */
		foot?: Snippet;
	}

	let { label, help, disclosure, fact, children, stacked = false, foot }: Props = $props();
</script>

<LabelledRow {label} {help} {disclosure} {foot} looseColumn={!stacked} {stacked}>
	{#if children}{@render children()}{:else}<span class="fact" class:sentence={stacked}>
			{fact}
		</span>{/if}
</LabelledRow>

<style>
	.fact {
		color: var(--sift-ink-2);
		font: var(--text-body);
	}

	.fact.sentence {
		flex: 1 1 auto;
	}
</style>
