<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import CopiesChoice from '$lib/components/CopiesChoice.svelte';
	import { copiesOf, type FileCopy } from '$lib/organize/copies';
	import IntoSight from '$lib/library/IntoSight.svelte';
	import type { MovedFiles, SightQuestion } from '$lib/library/into-sight';
	import { disambiguate } from '$lib/library/folder-names';
	import type { components } from '$lib/api/schema';

	export type MoveTarget = Pick<components['schemas']['FolderView'], 'id' | 'name'> & {
		path?: string;
	};

	interface Props {
		open?: boolean;
		count: number;
		name?: string | null;
		folders: readonly MoveTarget[];
		assetId?: string;
		files?: MovedFiles;
		onconfirm: (folderId: string, locationId: string | null) => void;
	}

	let {
		open = $bindable(false),
		count,
		name = null,
		folders,
		assetId,
		files,
		onconfirm
	}: Props = $props();

	let copies = $state<FileCopy[]>([]);
	let copy = $state<string | null>(null);

	$effect(() => {
		copies = [];
		copy = null;
		if (!open || assetId === undefined) return;
		const asked = assetId;
		void copiesOf(asked)
			.then((found) => {
				if (asked !== assetId) return;
				copies = found.filter((one) => one.reason === null);
				copy = copies.length > 1 ? copies[0].location_id : null;
			})
			.catch(() => {});
	});

	let chosen = $state('');

	$effect(() => {
		if (open) chosen = '';
	});

	const question = $derived.by((): SightQuestion | null => {
		if (!open || !chosen || !files) return null;
		return { files: copy ? { ...files, location_id: copy } : files, folder: chosen };
	});
	let asking = $state(false);

	const things = $derived(count === 1 ? name || 'this file' : `these ${counted(count)} files`);

	const options = $derived(
		disambiguate(
			folders.map((folder) => ({
				value: folder.id,
				label: folder.name,
				path: folder.path || folder.name
			}))
		)
	);
</script>

<ConfirmDialog
	bind:open
	title={count === 1 ? `Move ${name || 'this file'}?` : `Move ${counted(count)} files?`}
	consequence={`Move ${things} to another folder on your disk. ${count === 1 ? 'It keeps its' : 'They keep their'} Tags, People and ratings. You can undo this in App History.`}
	confirmLabel="Move"
	destructive={false}
	confirmDisabled={asking || !options.some((one) => one.value === chosen)}
	onconfirm={() => onconfirm(chosen, copy)}
>
	{#snippet extra()}
		<div class="where">
			<CopiesChoice {copies} bind:value={copy} label="Which copy to move" />
			<Field label="Move to">
				{#snippet control({ id, describedBy })}
					<Select {id} bind:value={chosen} {describedBy} {options} placeholder="Choose a folder" />
				{/snippet}
			</Field>
			<IntoSight {question} bind:asking />
		</div>
	{/snippet}
</ConfirmDialog>

<style>
	.where {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin-block-end: var(--space-5);
	}
</style>
