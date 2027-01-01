<script lang="ts">
	import { referenceVerdict, type ReferenceStrengths } from '$lib/people/faces.svelte';

	interface Props {
		personId: string;
		strengths: ReferenceStrengths | null;
	}

	let { personId, strengths }: Props = $props();

	const held = $derived(strengths?.people[personId] ?? 0);
	const verdict = $derived(referenceVerdict(personId, strengths));
</script>

{#if held > 0}
	<span class="count" class:weak={verdict === 'weak'}>
		{verdict === 'weak' ? 'Only ' : ''}{held}
		{held === 1 ? 'photo' : 'photos'}
	</span>
{/if}

<style>
	.count {
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		white-space: nowrap;
	}

	.weak {
		color: var(--sift-warn);
	}
</style>
