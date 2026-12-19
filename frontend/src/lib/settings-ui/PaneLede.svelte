<script lang="ts">
	/* The one sentence under a pane's title: what somebody can do on the pane. */
	let { text }: { text: string } = $props();
</script>

<p class="lede">{text}</p>

<style>
	/* The face and ink are app.css's `.lede`; only the room before the first group is the pane's. */
	.lede {
		margin: 0 0 var(--space-6);
	}
</style>
