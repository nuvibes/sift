<script lang="ts" module>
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
		propertiesOf: (folder: Folder) => Promise<components['schemas']['FolderProperties']>;
	}

	let { propertiesOf }: Props = $props();

	let about = $state<Folder | null>(null);
	let onDisk = $state<components['schemas']['FolderProperties'] | null>(null);
	let factsFailed = $state(false);

	export async function askAboutProperties(folder: Folder) {
		about = folder;
		onDisk = null;
		factsFailed = false;
		try {
			const said = await propertiesOf(folder);
			if (about?.id === folder.id) onDisk = said;
		} catch {
			if (about?.id === folder.id) factsFailed = true;
		}
	}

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
							said: disk === null ? 'Reading\u2026' : (facts.size(disk.size_bytes) ?? facts.size(0))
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

	function onDay(seconds: number): string {
		return onRecord(seconds);
	}
</script>

<Modal
	open={about !== null}
	onOpenChange={(open) => {
		if (!open) about = null;
	}}
	title={about?.name ?? 'This folder'}
	description="See this folder's location, size, sharing and Hidden status."
	sheetClass="folder-facts"
	scrolls={false}
>
	<DataRows items={aboutFacts} key={(fact) => fact.name} label="Folder details">
		{#snippet row(fact)}
			<DataRow>
				{fact.name}
				{#snippet trailing()}{fact.said}{/snippet}
			</DataRow>
		{/snippet}
	</DataRows>
</Modal>

<style>
	:global(.folder-facts) {
		--sheet-inline: 34rem;
	}
</style>
