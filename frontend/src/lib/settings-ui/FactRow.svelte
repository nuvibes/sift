<script lang="ts">
	import type { Snippet } from 'svelte';

	import LabelledRow from '$lib/components/common/LabelledRow.svelte';

	interface Props {
		label: string;
		help?: string;
		disclosure?: string;
		fact?: string;
		children?: Snippet;
		stacked?: boolean;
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
