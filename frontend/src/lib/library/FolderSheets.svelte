<script lang="ts">
	/* The sheet a folder's menu opens: Share, which decides who may see it. */
	import ShareDialog from '$lib/components/ShareDialog.svelte';
	import type { ShareTarget } from '$lib/library/sharing';

	interface FolderNamed {
		id: string;
		name: string;
	}

	interface Props {
		/** After a share is written: a screen with a selection lets it go. */
		onapplied?: () => void;
	}

	let { onapplied }: Props = $props();

	let sharing = $state<ShareTarget[]>([]);
	let shareOpen = $state(false);

	function target(folder: FolderNamed): ShareTarget {
		return { type: 'folder', id: folder.id, label: folder.name };
	}

	export function share(folders: readonly FolderNamed[]): void {
		if (folders.length === 0) return;
		sharing = folders.map(target);
		shareOpen = true;
	}
</script>

<ShareDialog bind:open={shareOpen} targets={sharing} {onapplied} />
