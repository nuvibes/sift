<script lang="ts">
	import { api } from '$lib/api/client';
	import type { components } from '$lib/api/schema';
	import Empty from '$lib/components/common/Empty.svelte';
	import { libraryChanges, WalkingPace, whenChanged } from '$lib/library/changes.svelte';

	interface Props {
		id: string;
		scanQueued?: boolean;
		compact?: boolean;
	}

	let { id, scanQueued = false, compact = false }: Props = $props();

	let name = $state<string | null>(null);
	async function read(): Promise<void> {
		if (!compact) return;
		const wanted = id;
		const file = await api
			.get<components['schemas']['AssetDetail']>(`/assets/${encodeURIComponent(wanted)}`)
			.catch(() => null);
		if (wanted !== id) return;
		name = file && !file.concealed ? file.filename || file.original_filename || null : null;
	}
	$effect(() => {
		name = null;
		void read();
	});
	whenChanged(libraryChanges, new WalkingPace(read));
</script>

{#if compact}
	<div class="small">
		<Empty scope="block" icon="unknown_document">Sift can't find {name ?? 'this file'}.</Empty>
	</div>
{:else}
	<Empty scope="page" icon="unknown_document" title="Sift can't find this file">
		The file is still in your library, but it isn't in its folder. {#if scanQueued}
			Sift is about to scan its library folder, which finds the file if you moved it.
		{:else}
			Connect the file's drive, or scan its library folder if you moved it.
		{/if}
	</Empty>
{/if}

<style>
	.small {
		display: grid;
		place-items: center;
		block-size: 100%;
		overflow-wrap: anywhere;
		padding: var(--space-4) calc(var(--space-2) + var(--control-height) + var(--space-2));
	}
</style>
