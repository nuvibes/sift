<script lang="ts">
	import ConfirmDialog from './ConfirmDialog.svelte';
	import Drawer, { type DrawerSide } from './Drawer.svelte';

	interface Props {
		open?: boolean;
		beside?: boolean;
		side?: DrawerSide;
		onclose?: () => void;
		/** A question opened from inside the sheet. */
		asking?: boolean;
	}

	let {
		open = $bindable(false),
		beside = false,
		side = 'right',
		onclose,
		asking = false
	}: Props = $props();
</script>

<button type="button" class="page-thing">On the page</button>
<Drawer bind:open {beside} {side} {onclose} label="Swap">
	<p class="inside">Picked</p>
	<ConfirmDialog
		open={asking}
		title="Leave the swap?"
		consequence="Nothing is sent."
		confirmLabel="Leave"
		onconfirm={() => {}}
	/>
	{#snippet footer()}
		<button type="button" class="leave">Leave</button>
	{/snippet}
</Drawer>
