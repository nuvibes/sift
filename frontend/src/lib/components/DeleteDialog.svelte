<script lang="ts">
	import { counted, filesSaid, withCopies } from '$lib/entity/entity-counts';
	import { api } from '$lib/api/client';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import type { components } from '$lib/api/schema';
	import type { FilesAsked } from '$lib/library/bulk';
	import type { Everything } from '$lib/library/kept-selection.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import ChoiceCard from '$lib/components/common/ChoiceCard.svelte';
	import ChoiceGroup from '$lib/components/common/ChoiceGroup.svelte';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import {
		deleteConfirmationSkipped,
		rememberDeleteConfirmation
	} from '$lib/shell/remembered.svelte';

	export type DeleteMode = 'sift' | 'disk';

	interface Props {
		open?: boolean;
		count: number;
		name?: string | null;
		canDeleteFromDisk: boolean;
		unavailableReason?: string;
		ids?: string[];
		whole?: Everything | null;
		onconfirm: (mode: DeleteMode) => void;
	}

	type DeleteReach = components['schemas']['DeleteReach'];

	let {
		open = $bindable(false),
		count,
		name = null,
		canDeleteFromDisk,
		unavailableReason,
		ids = [],
		whole = null,
		onconfirm
	}: Props = $props();

	const about = $derived<FilesAsked | null>(
		whole ? { selection: whole.asked } : ids.length > 0 ? { asset_ids: ids } : null
	);

	const keptBy = (answer: DeleteReach) => answer.inside_archives + (answer.unwritable ?? 0);

	let reach = $state<DeleteReach | null>(null);
	let uncounted = $state(false);
	const counting = $derived(canDeleteFromDisk && about !== null && !reach && !uncounted);

	$effect(() => {
		if (!open || !canDeleteFromDisk || about === null) return;
		const asked = about;
		reach = null;
		uncounted = false;
		void api
			.post<DeleteReach>('/assets/delete/check', { body: asked })
			.then((answer) => {
				if (asked !== about) return;
				reach = answer;
				if (keptBy(answer) >= count) mode = 'sift';
			})
			.catch(() => {
				if (asked === about) uncounted = reach === null;
			});
	});

	whenChanged(libraryChanges, () => {
		if (!open || !canDeleteFromDisk || about === null) return;
		const asked = about;
		void api
			.post<DeleteReach>('/assets/delete/check', { body: asked })
			.then((answer) => {
				if (asked !== about || JSON.stringify(answer) === JSON.stringify(reach)) return;
				reach = answer;
				uncounted = false;
				if (keptBy(answer) >= count) mode = 'sift';
			})
			.catch(() => {});
	});

	const allInside = $derived(
		reach !== null && reach.inside_archives > 0 && reach.inside_archives >= count
	);
	const allKept = $derived(reach !== null && keptBy(reach) > 0 && keptBy(reach) >= count);
	const kept = $derived(reach !== null && !allKept ? keptBy(reach) : 0);
	const offersDisk = $derived(canDeleteFromDisk && !allKept);
	const unavailable = $derived(
		allKept
			? [reach?.why, reach?.unwritable_why].filter(Boolean).join(' ') || undefined
			: unavailableReason
	);

	let mode = $state<DeleteMode>('sift');

	let confirming = $state(false);

	let dontAskAgain = $state(false);

	$effect(() => {
		if (open) {
			mode = 'sift';
			dontAskAgain = false;
		}
	});

	const things = $derived(count === 1 ? name || 'this file' : `${counted(count)} files`);
	const going = $derived(count - kept);
	const copies = $derived(going + (reach?.extra_copies ?? 0));
	const allOf = (files: string) =>
		uncounted ? `every copy of ${files}` : withCopies(files, going, copies);
	const taken = $derived(allOf(kept > 0 ? filesSaid(going) : things));

	const diskConsequence = $derived(
		`Delete ${count === 1 ? 'the file' : 'the files'} from your disk and from Sift to free up space. This is permanent.`
	);

	const title = $derived(
		mode === 'sift' ? `Remove ${things} from Sift?` : `Delete ${taken} from disk?`
	);

	const what = $derived(
		count === 1
			? allOf('the file')
			: uncounted || kept > 0 || copies > going
				? taken
				: `these ${counted(count)} files`
	);
	const deletes = $derived(
		counting
			? `Sift is counting the copies of ${count === 1 ? 'the file' : 'the files'} on your disk.`
			: uncounted
				? `Sift couldn't count the copies. This deletes ${what} from your disk and from Sift.`
				: `This deletes ${what} from your disk and from Sift.`
	);

	const consequence = $derived(
		mode === 'disk'
			? `${deletes} ${count === 1 ? "The file doesn't" : "The files don't"} go to the Recycle Bin, so you can't restore ${count === 1 ? 'it' : 'them'}.`
			: allInside
				? `This doesn't change the .zip file, and later scans skip ${count === 1 ? 'this picture' : 'these pictures'}. To add ${count === 1 ? 'the picture' : 'the pictures'} back, use Try again in Organize > Skipped.`
				: `Your ${count === 1 ? 'file stays' : 'files stay'} on your disk, and later scans skip ${count === 1 ? 'it' : 'them'}. To add ${count === 1 ? 'it' : 'them'} back, use Try again in Organize > Skipped.`
	);

	const LOST =
		'without Tags, People, Collections, Loops, ratings, Favorites, views, sharing or Hidden status.';
	const siftNote = $derived(
		count === 1
			? `Your file stays on your disk, and later scans skip it. To add it back, use Try again in Organize > Skipped. It comes back as a new file, ${LOST}`
			: `Your files stay on your disk, and later scans skip them. To add them back, use Try again in Organize > Skipped. They come back as new files, ${LOST}`
	);

	const said = $derived(phoneWidth.yes && mode === 'sift' && !allInside);

	const leftBehind = $derived.by(() => {
		if (!reach || kept === 0) return undefined;
		const { inside_archives: inside, unwritable = 0 } = reach;
		const said: string[] = [];
		if (inside > 0)
			said.push(
				`${inside === 1 ? 'One of these is a picture' : `${counted(inside)} of these are pictures`} inside a .zip file, so Sift can't delete ${inside === 1 ? 'it' : 'them'} from your disk.`
			);
		if (unwritable > 0)
			said.push(
				unwritable === 1
					? "Sift can't delete one of these files."
					: `Sift can't delete ${counted(unwritable)} of these files.`
			);
		return said.join(' ');
	});

	const waits = $derived(mode === 'disk' && counting);
	const confirmLabel = $derived(
		mode === 'sift' ? 'Remove from Sift' : waits ? 'Counting\u2026' : 'Delete from disk'
	);

	function answered() {
		if (mode === 'sift') {
			onconfirm('sift');
			return;
		}
		if (deleteConfirmationSkipped()) {
			onconfirm('disk');
			return;
		}
		confirming = true;
	}

	function confirmed() {
		if (dontAskAgain) rememberDeleteConfirmation();
		onconfirm('disk');
	}
</script>

<ConfirmDialog
	bind:open
	{title}
	{consequence}
	says={!said}
	{confirmLabel}
	confirmDisabled={waits}
	destructive={mode === 'disk'}
	onconfirm={answered}
>
	{#snippet extra()}
		<div class="tiers">
			<ChoiceGroup
				label="What to do with {things}"
				layout="column"
				value={mode}
				onchange={(next) => (mode = next as DeleteMode)}
			>
				<ChoiceCard value="sift" icon="cancel" name="Remove from Sift" note={siftNote} />

				{#if offersDisk}
					<ChoiceCard
						value="disk"
						icon="delete"
						name="Delete from disk"
						note={diskConsequence}
						footnote={leftBehind}
					/>
				{/if}
			</ChoiceGroup>

			{#if !offersDisk && unavailable}
				<p class="unavailable">{unavailable}</p>
			{/if}
		</div>
	{/snippet}
</ConfirmDialog>

<ConfirmDialog
	bind:open={confirming}
	title="Permanently delete {taken}?"
	consequence="This permanently deletes {kept > 0
		? taken
		: allOf(
				count === 1 ? name || 'this file' : `these ${counted(count)} files`
			)} from your disk, and you can't undo it."
	confirmLabel="Delete permanently"
	consequenceClass="asked-again"
	destructive={true}
	onconfirm={confirmed}
>
	{#snippet extra()}
		<div class="again">
			<Pressable
				class="tick"
				feedback="wash"
				radius="md"
				aria-pressed={dontAskAgain}
				onclick={() => (dontAskAgain = !dontAskAgain)}
			>
				<Checkbox state={dontAskAgain ? 'on' : 'off'} mark />
				<span>I understand that this is permanent. Don't ask me again.</span>
			</Pressable>
		</div>
	{/snippet}
</ConfirmDialog>

<style>
	.tiers {
		margin: 0 0 var(--space-5);
	}

	.again {
		margin: 0 0 var(--space-3);
	}

	:global(.consequence.asked-again.asked-again) {
		margin-block-end: var(--space-2);
	}

	.again :global(.tick) {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		inline-size: 100%;
		padding: var(--space-2) var(--space-3);
		text-align: start;
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}

	.unavailable {
		margin: var(--space-2) 0 0;
		padding: var(--space-3);
		font: var(--text-body-sm);
		color: var(--sift-ink-2);
	}
</style>
