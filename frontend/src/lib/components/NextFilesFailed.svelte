<script lang="ts">
	/* NOT ON THE GALLERY: the foot of a joined wall of files, when the page after it can't be read. */
	import { Button, Problem } from '$lib/components/common';

	let { onagain }: { onagain: () => void } = $props();
</script>

<div class="failed">
	<Problem message="Sift couldn't load the next files." />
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
