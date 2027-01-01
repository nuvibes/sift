<script lang="ts">
	let { text }: { text: string } = $props();
</script>

<p class="lede">{text}</p>

<style>
	.lede {
		margin: 0 0 var(--space-6);
	}
</style>
