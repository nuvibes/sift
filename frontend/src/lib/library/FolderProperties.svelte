<script lang="ts" module>
	/** "1,954 Files": a grouped number and an agreeing plural, as a properties panel writes it. */
	export function countOf(many: number, what: string): string {
		return `${many.toLocaleString()} ${many === 1 ? what : `${what}s`}`;
	}
</script>

<script lang="ts">
	import { onRecord } from '$lib/shell/when';
	import * as facts from '$lib/library/facts';
	import Modal from '$lib/components/common/Modal.svelte';
	import DataRows from '$lib/components/common/DataRows.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import type { Folder } from '$lib/library/tree';
	import type { components } from '$lib/api/schema';

	interface Props {
		/** The one request for a folder's properties, which its caller also keeps the answer of. */
		propertiesOf: (folder: Folder) => Promise<components['schemas']['FolderProperties']>;
	}

	let { propertiesOf }: Props = $props();

	/* WHAT A FOLDER IS: the panel a file manager opens on right-click, from one request
	 * (`/library/folders/{id}/properties`) so count and size describe one moment. */
	/* `onDisk`, not `facts`, which is the imported formatter's name. */
	let about = $state<Folder | null>(null);
	let onDisk = $state<components['schemas']['FolderProperties'] | null>(null);
	let factsFailed = $state(false);

	export async function askAboutProperties(folder: Folder) {
		about = folder;
		onDisk = null;
		factsFailed = false;
		try {
			const said = await propertiesOf(folder);
			// Still the folder the panel is open on, or a slow answer would land under another name.
			if (about?.id === folder.id) onDisk = said;
		} catch {
			// A guest, or a folder whose disk moved: the two rows still true are drawn.
			if (about?.id === folder.id) factsFailed = true;
		}
	}

	/** The facts, as rows, keyed for `DataRows`, which holds a list under the pointer. */
	const aboutFacts = $derived.by(() => {
		const folder = about;
		if (folder === null) return [];
		const disk = onDisk;
		const waiting = disk === null && !factsFailed;
		return [
			{
				name: 'Location',
				said: disk?.location ?? (waiting ? 'Reading\u2026' : folder.rel_path || folder.name)
			},
			...(factsFailed
				? []
				: [
						{
							name: 'Size on disk',
							said: disk === null ? 'Reading\u2026' : inBytes(disk.size_bytes)
						},
						{
							name: 'Contains',
							said:
								disk === null
									? 'Reading\u2026'
									: `${countOf(disk.file_count, 'File')}, ${countOf(disk.folder_count, 'Folder')}`
						},
						{
							name: 'Created',
							said:
								disk === null
									? 'Reading\u2026'
									: disk.created_at === null
										? 'Not known'
										: onDay(disk.created_at)
						}
					]),
			{ name: 'Shared', said: folder.shared || folder.shared_here ? 'Yes' : 'No' },
			{ name: 'Hidden', said: folder.hidden ? 'Yes' : 'No' }
		];
	});

	/** The exact byte count beside the round one (`facts.size`, the app's one formatter): one is read,
	 *  the other compared. */
	function inBytes(many: number): string {
		return `${facts.size(many) ?? '0 B'} (${many.toLocaleString()} bytes)`;
	}

	/** When it was made, in the reader's own zone. Seconds from the server, milliseconds to `Date`. */
	function onDay(seconds: number): string {
		return onRecord(seconds);
	}
</script>

<!-- What this folder is: the shared sheet and row list every "here are some facts" surface uses. -->
<Modal
	open={about !== null}
	onOpenChange={(open) => {
		if (!open) about = null;
	}}
	title={about?.name ?? 'This folder'}
	description="What Sift has recorded about this folder."
	sheetClass="folder-facts"
	scrolls={false}
>
	<DataRows
		items={aboutFacts}
		key={(fact) => fact.name}
		label="What Sift has recorded about this folder"
	>
		{#snippet row(fact)}
			<DataRow>
				{fact.name}
				{#snippet trailing()}{fact.said}{/snippet}
			</DataRow>
		{/snippet}
	</DataRows>
</Modal>

<style>
	/* Wider than a sheet's default, for a full path and a size written twice, which would
	   otherwise wrap under their labels. */
	:global(.folder-facts) {
		--sheet-inline: 34rem;
	}
</style>
