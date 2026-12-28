<script lang="ts">
	/* NOT ON THE GALLERY: the one line a wall's header says while files arrive. */
	import { AssetLink } from '$lib/components/common';
	import { counted } from '$lib/entity/entity-counts';
	import { imports } from '$lib/library/imports.svelte';
</script>

{#if imports.arriving > 0}
	<!-- A figure only where the queue's first page held every task still to do. -->
	<span class="working" role="status">
		<span class="pip"></span>
		<span class="what">
			Importing
			{#if !imports.arrivingWhole}
				files
			{:else if imports.arriving === 1 && imports.arrivingFile}
				<AssetLink id={imports.arrivingFile.id}>{imports.arrivingFile.name}</AssetLink>
			{:else}
				{imports.arriving === 1 ? '1 file' : `${counted(imports.arriving)} files`}
			{/if}
		</span>
	</span>
{/if}

<style>
	.working {
		display: inline-flex;
		align-items: center;
		gap: var(--space-2);
		color: var(--sift-ink-3);
		font: var(--text-label);
	}

	/* A long name wraps rather than widening the header. */
	.what {
		min-inline-size: 0;
		overflow-wrap: anywhere;
	}

	/* The same in-progress colour the rest of the app uses, so a glance reads it without a legend. */
	.pip {
		width: var(--space-2);
		height: var(--space-2);
		border-radius: var(--radius-full);
		background: var(--sift-warn);
	}
</style>
