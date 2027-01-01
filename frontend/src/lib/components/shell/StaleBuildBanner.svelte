<script lang="ts">
	/* NOT ON THE GALLERY: it is one sentence and a button, drawn only when a live server has changed underneath a running window: a condition the gallery cannot produce and should not fake. */

	import Button from '$lib/components/common/Button.svelte';
	import ShellBanner from '$lib/components/common/ShellBanner.svelte';
	import { build } from '$lib/shell/build.svelte';
</script>

{#if build.stale}
	<ShellBanner>
		Sift was updated. Reload the page to use the new version.
		{#snippet action()}
			<Button tone="primary" icon="cached" onclick={() => build.reload()}>Refresh</Button>
		{/snippet}
	</ShellBanner>
{/if}
