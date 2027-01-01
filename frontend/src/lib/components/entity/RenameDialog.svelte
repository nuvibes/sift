<script lang="ts">
	/* NOT ON THE GALLERY: it is `ConfirmDialog` with one `Field` in it, both of which the gallery draws. */
	import ConfirmDialog from '$lib/components/common/ConfirmDialog.svelte';
	import Field from '$lib/components/common/Field.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';

	interface Props {
		open: boolean;
		named: string;
		consequence: string;
		value: string;
		maxlength: number;
		portalTo?: Element | null;
		onconfirm: () => void;
	}

	let {
		open = $bindable(false),
		named,
		consequence,
		value = $bindable(''),
		maxlength,
		portalTo,
		onconfirm
	}: Props = $props();

	let naming = $state<HTMLElement | null>(null);
</script>

<ConfirmDialog
	bind:open
	title={named ? `Rename "${named}"?` : 'Rename'}
	{consequence}
	confirmLabel="Save"
	destructive={false}
	confirmDisabled={value.trim().length === 0}
	{portalTo}
	onOpenAutoFocus={(event) => {
		event.preventDefault();
		naming?.querySelector('input')?.focus();
	}}
	{onconfirm}
>
	{#snippet extra()}
		<div class="naming" bind:this={naming}>
			<Field label="Name">
				{#snippet control({ id, describedBy })}
					<TextInput {id} bind:value {maxlength} autocomplete="off" {describedBy} />
				{/snippet}
			</Field>
		</div>
	{/snippet}
</ConfirmDialog>

<style>
	.naming {
		margin-block-end: var(--space-6);
	}
</style>
