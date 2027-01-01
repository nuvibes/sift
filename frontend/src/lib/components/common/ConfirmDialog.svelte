<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'ConfirmDialog',
		category: 'surface',
		role: 'a dialog that asks one question and offers one act and one way out',
		basis: 'composes:Modal',
		states: ['plain', 'destructive']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: the dialog behaviour IS bits-ui's: one layer down, in Modal, which this composes. */
	import type { Snippet } from 'svelte';
	import Modal from './Modal.svelte';
	import MoreAbout from './MoreAbout.svelte';
	import { SHEET_ACT } from './enter-presses';

	interface Props {
		open?: boolean;
		title: string;
		consequence: string;
		says?: boolean;
		more?: string;
		confirmLabel: string;
		destructive?: boolean;
		extra?: Snippet;
		below?: Snippet;
		confirmDisabled?: boolean;
		cancelLabel?: string;
		consequenceClass?: string;
		portalTo?: Element | null;
		onOpenAutoFocus?: (event: Event) => void;
		onconfirm: () => void;
	}

	let {
		open = $bindable(false),
		title,
		consequence,
		says = true,
		more,
		confirmLabel,
		destructive = true,
		extra,
		below,
		confirmDisabled = false,
		cancelLabel,
		consequenceClass,
		portalTo,
		onOpenAutoFocus,
		onconfirm
	}: Props = $props();

	function confirm() {
		open = false;
		onconfirm();
	}
</script>

<Modal
	bind:open
	{title}
	description={says ? consequence : undefined}
	descriptionClass={consequenceClass}
	{portalTo}
	{onOpenAutoFocus}
	insistent
>
	{#snippet children({ Cancel, Act })}
		{#if more}<MoreAbout text={more} />{/if}
		{#if extra}{@render extra()}{/if}

		<div class="buttons">
			<Cancel class="cancel">{cancelLabel ?? 'Cancel'}</Cancel>
			<Act
				class="confirm {destructive ? 'destructive' : ''}"
				{...destructive ? {} : { [SHEET_ACT]: '' }}
				disabled={confirmDisabled}
				onclick={confirm}
			>
				{confirmLabel}
			</Act>
		</div>

		{#if below}{@render below()}{/if}
	{/snippet}
</Modal>

<style>
</style>
