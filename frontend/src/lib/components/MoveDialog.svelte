<script lang="ts">
	import { counted } from '$lib/entity/entity-counts';
	/*
	 * Where to move files, asked before the disk is touched: once for the whole selection, every
	 * time, with the count and a sentence saying it moves the file on your disk.
	 */
	import { ConfirmDialog, Field, Select } from '$lib/components/common';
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
		/** Named in every sentence. */
		count: number;
		/** The one file's name; absent for several, and for one this screen may not name. */
		name?: string | null;
		folders: readonly MoveTarget[];
		/** The one file being moved, whose copies are offered when it is stored in more than one place. */
		assetId?: string;
		/** What is moved, to say whom the folder chosen would show it to. */
		files?: MovedFiles;
		/** The folder, and the copy chosen (null when there was nothing to choose). */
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

	/* Only the copies that can be moved are offered; the server refuses the rest anyway. */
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
			.catch(() => {
				// Moved without a copy named: the server's sentence says why it was not.
			});
	});

	/* Nothing chosen on open: a destination filled in for somebody is not one they picked. */
	let chosen = $state('');

	$effect(() => {
		if (open) chosen = '';
	});

	const question = $derived.by((): SightQuestion | null => {
		if (!open || !chosen || !files) return null;
		return { files: copy ? { ...files, location_id: copy } : files, folder: chosen };
	});
	/* The press waits for the sentence, or it could be confirmed unread. */
	let asking = $state(false);

	const things = $derived(count === 1 ? name || 'this file' : `these ${counted(count)} files`);

	/* Same-named folders are told apart by `disambiguate`. */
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
	consequence={`This moves ${things} to another folder on your disk and keeps ${count === 1 ? 'its' : 'their'} tags, People and ratings. To undo the move, open the file and press Undo move.`}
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
	/* The copy, when there is one to choose, above where it goes. */
	.where {
		display: flex;
		flex-direction: column;
		gap: var(--space-3);
		margin-block-end: var(--space-5);
	}
</style>
