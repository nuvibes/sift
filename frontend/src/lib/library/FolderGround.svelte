<script lang="ts">
	import ContextMenuGroup from '$lib/components/common/ContextMenuGroup.svelte';
	import ContextMenuItem from '$lib/components/common/ContextMenuItem.svelte';
	import VerbMenuItems from '$lib/components/common/VerbMenuItems.svelte';
	import { folderMenuParts, type FolderMarks } from '$lib/library/folder-verbs';
	import { session } from '$lib/shell/session.svelte';

	interface Props {
		onnew?: () => void;
		onproperties?: () => void;
		marks?: FolderMarks;
	}

	let { onnew, onproperties, marks }: Props = $props();

	const parts = $derived(folderMenuParts({ isAdmin: session.isAdmin, handlers: {} }, marks));
</script>

<ContextMenuGroup>
	{#if onnew && session.isAdmin}
		<ContextMenuItem icon="create_new_folder" label="Create folder" onselect={onnew} />
	{/if}
</ContextMenuGroup>
{#each parts as part (part[0].id)}
	<ContextMenuGroup>
		<VerbMenuItems verbs={part} ids={[]} />
	</ContextMenuGroup>
{/each}
<ContextMenuGroup>
	{#if onproperties}
		<ContextMenuItem icon="info" label="Properties" onselect={onproperties} />
	{/if}
</ContextMenuGroup>
