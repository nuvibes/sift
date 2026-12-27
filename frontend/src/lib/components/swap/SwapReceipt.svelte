<script lang="ts">
	/*
	 * A swap's receipt, read by its session: the Done screen, and what History opens for the swap.
	 * Undo asks once, then hands the swap's Undo to a task on Activity: every file the swap landed
	 * leaves the library, and the disk where they sit in the swap's own folder. The receipt is read
	 * again as the task moves, until it says undone.
	 *
	 * NOT ON THE GALLERY: it reads a receipt by its session; the card it draws, SwapReceiptCard, is.
	 */
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { ApiError, isMissing } from '$lib/api/client';
	import { ConfirmDialog, Empty, Problem, Skeleton } from '$lib/components/common';
	import { jobChanges, whenChanged } from '$lib/library/changes.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import SwapReceiptCard from './SwapReceiptCard.svelte';
	import { readReceipt, undoingWords, undoQuestion, undoSwap, type SwapReceipt } from './receipt';

	interface Props {
		sessionId: string;
	}

	let { sessionId }: Props = $props();

	/* The id as a value: a page that reads its session again hands the same id over and over, and
	   only a different swap reads a receipt again. An ended swap's receipt changes only by its own
	   Undo: its press answers here, and its task is followed on the queue's bell. */
	const id = $derived(sessionId);

	/** How long to wait for a receipt the swap's end is still writing, and how often to look. */
	const LOOK_AGAIN_MS = 2000;
	const LOOKS = 3;

	let receipt = $state<SwapReceipt | null>(null);
	let missing = $state(false);
	let failed = $state(false);
	let failure = $state<unknown>(null);
	let undoing = $state(false);
	let problem = $state<string | null>(null);
	let asking = $state(false);

	$effect(() => {
		const reading = id;
		// What is shown stays until the answer is in; another swap's receipt goes straight away.
		// Read untracked, so the answer landing here does not read it again.
		if (untrack(() => receipt?.session_id) !== reading) receipt = null;
		missing = false;
		failed = false;
		problem = null;
		let stopped = false;
		let timer: ReturnType<typeof setTimeout> | undefined;
		const look = async (left: number): Promise<void> => {
			try {
				const read = await readReceipt(reading);
				if (!stopped) receipt = read;
			} catch (error) {
				if (stopped) return;
				if (!isMissing(error)) [failed, failure] = [true, error];
				else if (left > 1) timer = setTimeout(() => void look(left - 1), LOOK_AGAIN_MS);
				else missing = true;
			}
		};
		void look(LOOKS);
		return () => {
			stopped = true;
			if (timer !== undefined) clearTimeout(timer);
		};
	});

	/* While the Undo's task runs, each move of the queue reads the receipt again. */
	whenChanged(jobChanges, () => {
		const shown = receipt;
		if (!shown?.undoing) return;
		void readReceipt(shown.session_id).then(
			(read) => {
				if (receipt?.session_id === read.session_id) receipt = read;
			},
			() => undefined
		);
	});

	const question = $derived(receipt ? undoQuestion(receipt) : null);
	const undoLabel = $derived(receipt?.two_way ? 'Undo this exchange' : 'Undo this swap');

	async function undo(): Promise<void> {
		if (!receipt || undoing) return;
		undoing = true;
		problem = null;
		try {
			receipt = await undoSwap(receipt.session_id);
			if (receipt.undoing) toasts.show(undoingWords(receipt));
		} catch (error) {
			problem =
				error instanceof ApiError
					? (error.detail ?? error.message)
					: "The swap couldn't be undone. Try again.";
		} finally {
			undoing = false;
		}
	}

	function openFolder(): void {
		if (receipt?.folder) void goto(`/browse?in=${encodeURIComponent(receipt.folder.id)}`);
	}
</script>

{#if receipt}
	<SwapReceiptCard
		{receipt}
		{undoing}
		{problem}
		onopen={openFolder}
		onundo={() => (asking = true)}
	/>
	{#if question}
		<ConfirmDialog
			bind:open={asking}
			title={question.title}
			consequence={question.consequence}
			confirmLabel={undoLabel}
			onconfirm={() => void undo()}
		/>
	{/if}
{:else if missing}
	<Empty icon="swap_horiz" scope="block">Sift kept no receipt for this swap.</Empty>
{:else if failed}
	<Problem {failure} message="The receipt couldn't be read. Try again later." />
{:else}
	<Skeleton lines={4} />
{/if}
