<script lang="ts">
	/* WHY NOT SHARED: button: a test-only harness. */
	import FileActions from './FileActions.svelte';

	interface Props {
		id: string;
		filename: string | null;
		onrenamed?: (filename: string | null) => void;
		held?: boolean;
		first?: { id: string; read: Promise<never> } | null;
	}

	let { id, filename, onrenamed, held = false, first = null }: Props = $props();
</script>

<FileActions {id} {filename} {onrenamed} {held} {first}>
	{#snippet children({ canOrganize, rename, undo, undoLabel })}
		{#if canOrganize}
			<button type="button" onclick={rename}>Rename</button>
		{/if}
		{#if undo}
			<button type="button" onclick={undo}>{undoLabel}</button>
		{/if}
	{/snippet}
</FileActions>
