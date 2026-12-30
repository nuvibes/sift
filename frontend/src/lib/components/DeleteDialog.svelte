<script lang="ts">
	import { counted, filesSaid, withCopies } from '$lib/entity/entity-counts';
	/*
	 * The two-tier delete, the safe tier chosen when it opens and listed first; the disk tier,
	 * which has no undo, asks again. Disk is an admin's.
	 * Asked on open: pictures inside a ZIP, and files in a folder Sift may not write in, are never
	 * deleted from disk, so that card gives way for them.
	 */
	import { api } from '$lib/api/client';
	import { libraryChanges, whenChanged } from '$lib/library/changes.svelte';
	import type { components } from '$lib/api/schema';
	import type { FilesAsked } from '$lib/library/bulk';
	import type { Everything } from '$lib/library/kept-selection.svelte';
	import { phoneWidth } from '$lib/components/common/phone-width.svelte';
	import {
		Checkbox,
		ChoiceCard,
		ChoiceGroup,
		ConfirmDialog,
		Pressable
	} from '$lib/components/common';
	import {
		deleteConfirmationSkipped,
		rememberDeleteConfirmation
	} from '$lib/shell/remembered.svelte';

	export type DeleteMode = 'sift' | 'disk';

	interface Props {
		open?: boolean;
		/** In every sentence: "delete these?" with no number deletes thirty meaning one. */
		count: number;
		/** The one file's name; absent for several, and for one this screen may not name. */
		name?: string | null;
		canDeleteFromDisk: boolean;
		unavailableReason?: string;
		ids?: string[];
		/** Everything a wall matches, in the place of `ids`. */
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

	/** The files the check is asked about, or null where there are none. */
	const about = $derived<FilesAsked | null>(
		whole ? { selection: whole.asked } : ids.length > 0 ? { asset_ids: ids } : null
	);

	/** How many of the files a delete from disk leaves where they are. */
	const keptBy = (answer: DeleteReach) => answer.inside_archives + (answer.unwritable ?? 0);

	let reach = $state<DeleteReach | null>(null);
	/** The check failed, so how many copies there are is not known. */
	let uncounted = $state(false);
	/* Until the check answers, a delete from disk would say fewer copies than it takes. */
	const counting = $derived(canDeleteFromDisk && about !== null && !reach && !uncounted);

	/* Asked on every open; a late answer for another selection is dropped. */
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
				// The card stays, the question says every copy goes, and the route says why if it refuses.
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
			.catch(() => {
				// The answer as drawn stays.
			});
	});

	const allInside = $derived(
		reach !== null && reach.inside_archives > 0 && reach.inside_archives >= count
	);
	const allKept = $derived(reach !== null && keptBy(reach) > 0 && keptBy(reach) >= count);
	/* Some, not all: the disk card stays, and says how many it leaves. */
	const kept = $derived(reach !== null && !allKept ? keptBy(reach) : 0);
	const offersDisk = $derived(canDeleteFromDisk && !allKept);
	const unavailable = $derived(
		allKept
			? [reach?.why, reach?.unwritable_why].filter(Boolean).join(' ') || undefined
			: unavailableReason
	);

	// The safe tier, every time it opens; never remembered.
	let mode = $state<DeleteMode>('sift');

	let confirming = $state(false);

	/* Reset on every open; only what was WRITTEN survives (`remembered.svelte`). */
	let dontAskAgain = $state(false);

	$effect(() => {
		if (open) {
			mode = 'sift';
			dontAskAgain = false;
		}
	});

	const things = $derived(count === 1 ? name || 'this file' : `${counted(count)} files`);
	/* What a delete from disk takes, without the files it leaves, and with every copy of the rest. */
	const going = $derived(count - kept);
	const copies = $derived(going + (reach?.extra_copies ?? 0));
	const allOf = (files: string) =>
		uncounted ? `every copy of ${files}` : withCopies(files, going, copies);
	const taken = $derived(allOf(kept > 0 ? filesSaid(going) : things));

	/* Says BOTH halves: gone from the disk AND from Sift. */
	const diskConsequence = $derived(
		`Free up space by deleting ${count === 1 ? 'the file' : 'the files'} from your disk as well as from Sift. A deleted file can't be recovered.`
	);

	const title = $derived(
		mode === 'sift' ? `Remove ${things} from Sift?` : `Delete ${taken} from disk?`
	);

	/* The safe tier's way back, for a file and an archived picture alike, is Try again under
	   Organize > Skipped: a scan leaves a removed file out until then. */
	const what = $derived(
		count === 1
			? allOf('the file')
			: uncounted || kept > 0 || copies > going
				? taken
				: `all ${counted(count)} files`
	);
	const deletes = $derived(
		counting
			? `Sift is counting the copies of ${count === 1 ? 'the file' : 'the files'} on your disk.`
			: uncounted
				? `Sift couldn't count the copies, and this deletes ${what} from your disk and from Sift.`
				: `This deletes ${what} from your disk and from Sift.`
	);

	const consequence = $derived(
		mode === 'disk'
			? `${deletes} Nothing goes to the Recycle Bin, so you can't get deleted files back.`
			: allInside
				? `The ZIP file stays as it is, and later scans skip ${count === 1 ? 'this picture' : 'these pictures'}. To get ${count === 1 ? 'the picture' : 'the pictures'} back, press Try again under Organize > Skipped.`
				: `Your ${count === 1 ? 'file stays' : 'files stay'} on disk, and later scans skip ${count === 1 ? 'it' : 'them'}. To get ${count === 1 ? 'the file' : 'the files'} back in Sift, press Try again under Organize > Skipped.`
	);

	/* A removal deletes the file's whole record, so all of it is said, in the words of Skipped's own
	   card (`SkippedQueue.survey`). */
	const LOST =
		'without its tags, people, Collections, Loops, ratings, Favorites, views, sharing or anything else added to it, hiding it included.';
	const siftNote = $derived(
		count === 1
			? `Your file stays on disk, and scans skip the file until you press Try again under Organize > Skipped. The file then comes back as a new file, ${LOST}`
			: `Your files stay on disk, and scans skip the files until you press Try again under Organize > Skipped. Each file then comes back as a new file, ${LOST}`
	);

	/* The safe card says the same as the sentence over it, and a phone has no room for both. */
	const said = $derived(phoneWidth.yes && mode === 'sift' && !allInside);

	const leftBehind = $derived.by(() => {
		if (!reach || kept === 0) return undefined;
		const { inside_archives: inside, unwritable = 0 } = reach;
		const said: string[] = [];
		if (inside > 0)
			said.push(
				`${inside === 1 ? 'One of these is a picture' : `${counted(inside)} of these are pictures`} inside a ZIP file, and Sift leaves ${inside === 1 ? 'it' : 'them'} there.`
			);
		if (unwritable > 0)
			said.push(
				`${unwritable === 1 ? 'One of these is' : `${counted(unwritable)} of these are`} in a folder Sift can't change, and Sift leaves ${unwritable === 1 ? 'that file' : 'those files'} there.`
			);
		return said.join(' ');
	});

	const waits = $derived(mode === 'disk' && counting);
	const confirmLabel = $derived(
		mode === 'sift' ? 'Remove from Sift' : waits ? 'Counting\u2026' : 'Delete from disk'
	);

	/* `confirming` is set, and the two dialogs are never open together. */
	function answered() {
		if (mode === 'sift') {
			onconfirm('sift');
			return;
		}
		/* Read when needed, since another tab can change it; the two cards are never skipped. */
		if (deleteConfirmationSkipped()) {
			onconfirm('disk');
			return;
		}
		confirming = true;
	}

	/** The box is written only here, after the press. */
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
				<!--
				Each card wears its action's glyph; `cancel` OUTLINED, since filled means a failed
				job.
				-->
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

<!-- The second question: plainer, the number and "permanently". -->
<ConfirmDialog
	bind:open={confirming}
	title="Permanently delete {taken}?"
	consequence="Sift deletes {kept > 0
		? taken
		: allOf(
				count === 1 ? name || 'this file' : `these ${counted(count)} files`
			)} from your disk immediately and keeps no copy. A deleted file can't be recovered."
	confirmLabel="Delete permanently"
	consequenceClass="asked-again"
	destructive={true}
	onconfirm={confirmed}
>
	{#snippet extra()}
		<!--
		Turning the guard off, on the guard itself; remembered only once the red button is pressed.
		-->
		<div class="again">
			<Pressable
				class="tick"
				feedback="wash"
				radius="md"
				aria-pressed={dontAskAgain}
				onclick={() => (dontAskAgain = !dontAskAgain)}
			>
				<Checkbox state={dontAskAgain ? 'on' : 'off'} mark />
				<span>I understand that deleted files can't be recovered. Don't ask me again.</span>
			</Pressable>
		</div>
	{/snippet}
</ConfirmDialog>

<style>
	.tiers {
		margin: 0 0 var(--space-5);
	}

	.again {
		/* No top margin: the sentence above gives its space up instead (`.asked-again`). */
		margin: 0 0 var(--space-3);
	}

	/*
	 * Written twice to outrank `.sheet .consequence` without naming `.sheet` (the anchored-globals
	 * gate).
	 */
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
