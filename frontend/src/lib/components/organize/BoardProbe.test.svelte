<script lang="ts">
	import BoardCard from './BoardCard.svelte';
	import type { Card } from '$lib/organize/bands';
	import type { Queue } from '$lib/organize/organize.svelte';

	let { card }: { card: Card<Queue> } = $props();
</script>

<ul aria-label="Organize">
	<li><BoardCard {card} /></li>
</ul>
