<script lang="ts">
	/* The question before files leave a Collection: which ones, and that they leave nothing else. */
	import { ConfirmDialog } from '$lib/components/common';
	import NamedFew from '$lib/components/entity/NamedFew.svelte';
	import { counted } from '$lib/entity/entity-counts';

	interface Props {
		open: boolean;
		files: { original_filename?: string | null; concealed?: boolean }[];
		onconfirm: () => Promise<void>;
	}

	let { open = $bindable(), files, onconfirm }: Props = $props();
</script>

<ConfirmDialog
	bind:open
	title={files.length > 1
		? `Remove ${counted(files.length)} files from the Collection?`
		: `Remove ${files[0]?.original_filename ?? 'this file'} from the Collection?`}
	consequence={files.length > 1
		? "This only removes the files from this Collection. It doesn't delete or move them."
		: "This only removes the file from this Collection. It doesn't delete or move it."}
	confirmLabel="Remove"
	extra={files.length > 1 ? leaving : undefined}
	{onconfirm}
/>

{#snippet leaving()}
	<NamedFew
		names={files.map(
			(item) =>
				item.original_filename ?? (item.concealed ? 'A file in Hidden' : 'A file with no name')
		)}
		noun="files"
	/>
{/snippet}
