<script lang="ts">
	/*
	 * Renaming a named thing: a confirmation with a box, since a name is shared vocabulary.
	 * NOT ON THE GALLERY: it is `ConfirmDialog` with one `Field` in it, both of which the gallery
	 * draws.
	 */
	import { ConfirmDialog, Field, TextInput } from '$lib/components/common';

	interface Props {
		open: boolean;
		/** The name as it is now, for the title. */
		named: string;
		/** What renaming it does, said under the title. */
		consequence: string;
		value: string;
		/** The longest name the route takes, so the box stops where the server does. */
		maxlength: number;
		/** The filled box, for a rename reached while a screen fills the window. */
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
	/* The buttons stand off the box as they do under a form (`.sheet form .buttons`). */
	.naming {
		margin-block-end: var(--space-6);
	}
</style>
