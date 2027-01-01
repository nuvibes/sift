<script lang="ts">
	/* NOT ON THE GALLERY: it reads a receipt by its session; the card it draws, SwapReceiptCard, is. */
	import { untrack } from 'svelte';
	import { goto } from '$app/navigation';
	import { ApiError, isMissing } from '$lib/api/client';
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Empty from '$lib/components/common/Empty.svelte';
	import Problem from '$lib/components/common/Problem.svelte';
	import Skeleton from '$lib/components/common/Skeleton.svelte';
	import { jobChanges, whenChanged } from '$lib/library/changes.svelte';
	import { toasts } from '$lib/shell/toasts.svelte';
	import SwapReceiptCard from './SwapReceiptCard.svelte';
	import { readReceipt, undoingWords, undoQuestion, undoSwap, type SwapReceipt } from './receipt';

	interface Props {
		sessionId: string;
	}

	let { sessionId }: Props = $props();

	const id = $derived(sessionId);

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
	const undoLabel = $derived(receipt?.two_way ? 'Undo this exchange' : 'Undo this Swap');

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
					: "Sift couldn't undo the Swap. Try again.";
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
	<Empty icon="swap_horiz" scope="block">This Swap doesn't have a receipt.</Empty>
{:else if failed}
	<Problem {failure} message="Sift couldn't load the receipt. Try again later." />
{:else}
	<Skeleton lines={4} />
{/if}
