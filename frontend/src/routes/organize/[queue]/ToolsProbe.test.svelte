<script lang="ts">
	import { onDestroy } from 'svelte';

	import Button from '$lib/components/common/Button.svelte';
	import type { OnTools } from '$lib/components/organize/OrganizeHeader.svelte';

	let { ontools }: { ontools?: OnTools } = $props();

	$effect(() => {
		ontools?.(tool);
	});
	onDestroy(() => ontools?.(null));
</script>

{#snippet tool()}
	<Button class="probe-tool">Probe tool</Button>
{/snippet}

<p class="probe-body">The work</p>
