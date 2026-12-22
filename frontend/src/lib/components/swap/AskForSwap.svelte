<script lang="ts">
	/*
	 * The one question before a guest's request for a swap is sent, whatever was asked for and from
	 * whichever menu (`swapAsk`).
	 * NOT ON THE GALLERY: it draws nothing until a guest presses Ask for a swap, and the dialog it
	 * draws has its own entry.
	 */
	import { ConfirmDialog } from '$lib/components/common';
	import { swapAsk } from '$lib/swap/ask.svelte';
	import { REQUEST_WORDS } from '$lib/swap/requests';
</script>

<ConfirmDialog
	bind:open={swapAsk.open}
	title={swapAsk.title}
	consequence={swapAsk.consequence}
	confirmLabel={REQUEST_WORDS.ask}
	destructive={false}
	onconfirm={() => void swapAsk.send()}
/>
