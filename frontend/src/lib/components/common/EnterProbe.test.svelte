<script lang="ts">
	/* A sheet of each shape Enter meets: one primary act beside a one-line and a multi-line box,
	   and a destructive question with a box in it. */
	import Button from './Button.svelte';
	import ConfirmDialog from './ConfirmDialog.svelte';
	import Modal from './Modal.svelte';
	import TextArea from './TextArea.svelte';
	import TextInput from './TextInput.svelte';

	let {
		shape,
		onact,
		disabled = false
	}: { shape: 'sheet' | 'destructive'; onact: () => void; disabled?: boolean } = $props();

	let open = $state(true);
	let line = $state('');
	let lines = $state('');
</script>

{#if shape === 'sheet'}
	<Modal bind:open title="Save this layout">
		{#snippet children()}
			<TextInput id="one-line" bind:value={line} />
			<TextArea id="many-lines" bind:value={lines} />
			<Button>Preview</Button>
			<Button tone="primary" {disabled} onclick={onact}>Save</Button>
		{/snippet}
	</Modal>
{:else}
	<ConfirmDialog
		bind:open
		title="Delete this?"
		consequence="It is gone for good."
		confirmLabel="Delete"
		onconfirm={onact}
	>
		{#snippet extra()}
			<TextInput id="one-line" bind:value={line} />
		{/snippet}
	</ConfirmDialog>
{/if}
