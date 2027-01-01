<script lang="ts">
	/* NOT ON THE GALLERY: the foot of a joined wall, when what comes after can't be read. */
	import Button from '$lib/components/common/Button.svelte';
	import Problem from '$lib/components/common/Problem.svelte';

	let { noun = 'files', onagain }: { noun?: string; onagain: () => void } = $props();
</script>

<div class="failed">
	<Problem message="Sift couldn't load the next {noun}." />
	<Button tone="secondary" onclick={onagain}>Try again</Button>
</div>

<style>
	.failed {
		display: grid;
		justify-items: center;
		gap: var(--space-2);
		padding-block: var(--space-4);
	}
</style>
