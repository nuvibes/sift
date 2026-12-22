<script lang="ts">
	/* Stands in for a child the page test does not draw, saying which. */
	let { name }: { name: string } = $props();
</script>

<div data-stands-for={name}></div>
