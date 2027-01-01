<script lang="ts">
	/* NOT ON THE GALLERY: it draws nothing of its own, only a box with a gap under it around what a screen hands in; the entity pages and the walls on the gallery are where it is seen. */
	import type { Snippet } from 'svelte';

	let { children }: { children: Snippet } = $props();
</script>

<div class="above">{@render children()}</div>

<style>
	.above {
		min-inline-size: 0;
		margin-block-end: var(--above-gap);
	}
</style>
