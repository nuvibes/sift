<script lang="ts">
	import LinkPreview from './LinkPreview.svelte';

	let { onOpenChange }: { onOpenChange?: (open: boolean) => void } = $props();
</script>

<LinkPreview openDelay={0} closeDelay={0} {onOpenChange}>
	{#snippet trigger({ props })}
		<a {...props} class="who" href="/people/example">Marisol Vane</a>
	{/snippet}
	{#snippet card()}
		<p class="said">Four files</p>
	{/snippet}
</LinkPreview>
