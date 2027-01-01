<script lang="ts">
	import Tooltip from './Tooltip.svelte';

	let { shrinks = false }: { shrinks?: boolean } = $props();
	let held = $state(false);

	export function hold(next: boolean) {
		held = next;
	}
</script>

<Tooltip label="Copy the filename" {shrinks} {held}>
	<button type="button">a-picture.jpg</button>
</Tooltip>
