<script lang="ts">
	import type { Snippet } from 'svelte';
	import IdentifiedPanel from './IdentifiedPanel.svelte';

	let tools = $state<Snippet | null>(null);
</script>

<div class="tabline">
	{#if tools}{@render tools()}{/if}
</div>
<IdentifiedPanel ontools={(reported: Snippet | null) => (tools = reported)} />
