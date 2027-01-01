<script lang="ts">
	/* WHY NOT FRAMED: this route draws nothing at all. */
	import { onMount } from 'svelte';
	import { page, type ReadonlyURLSearchParams } from '$app/state';
	import { enterAsset } from '$lib/player/asset-view';
	import { isFirstScreen } from '$lib/shell/navigation.svelte';

	function momentFromAddress(query: ReadonlyURLSearchParams, name = 't'): number | null {
		const raw = query.get(name);
		if (raw === null) return null;
		const ms = Number(raw);
		return Number.isFinite(ms) && ms >= 0 ? Math.floor(ms) : null;
	}

	onMount(() => {
		enterAsset(
			page.params.id ?? '',
			momentFromAddress(page.url.searchParams) ?? undefined,
			momentFromAddress(page.url.searchParams, 'until') ?? undefined,
			{ cold: isFirstScreen(page.url) }
		);
	});
</script>
