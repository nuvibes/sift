<script lang="ts">
	import { onDestroy } from 'svelte';

	import type { OnPaging } from '$lib/components/common/Pager.svelte';

	let { onpaging }: { onpaging?: OnPaging } = $props();

	$effect(() => {
		const total = Number(document.body.dataset.probeTotal ?? '0');
		onpaging?.({
			offset: 0,
			shown: Math.min(total, 24),
			total,
			noun: 'matches',
			loading: document.body.dataset.probeLoading !== undefined,
			onfirst: () => {},
			onprevious: () => {},
			onnext: () => {},
			onlast: () => {},
			onjump: () => {}
		});
	});
	onDestroy(() => onpaging?.(null));
</script>

<p class="probe-body">The work</p>
