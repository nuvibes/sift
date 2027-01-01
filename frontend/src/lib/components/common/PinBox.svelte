<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'PinBox',
		category: 'control',
		role: 'a PIN, one digit per cell',
		basis: 'bits-ui:PinInput',
		states: ['default', 'filled', 'focused', 'invalid', 'disabled']
	} satisfies DesignEntry;

	export const PIN_DIGITS = 6;
</script>

<script lang="ts">
	import { PinInput } from 'bits-ui';
	import { NOT_A_CREDENTIAL } from '$lib/forms/not-a-credential';

	interface Props {
		value?: string;
		element?: HTMLInputElement | null;
		id?: string;
		describedBy?: string;
		invalid?: boolean;
		disabled?: boolean;
		label?: string;
	}

	let {
		value = $bindable(''),
		element = $bindable(null),
		id,
		describedBy,
		invalid = false,
		disabled = false,
		label
	}: Props = $props();

	function onlyDigits(text: string): string {
		return text.replace(/\D/g, '');
	}
</script>

<PinInput.Root
	{...NOT_A_CREDENTIAL}
	bind:value
	bind:inputRef={element}
	inputId={id}
	maxlength={PIN_DIGITS}
	{disabled}
	pasteTransformer={onlyDigits}
	inputmode="numeric"
	autocomplete="off"
	pushPasswordManagerStrategy="none"
	aria-label={label}
	aria-describedby={describedBy}
	aria-invalid={invalid ? 'true' : undefined}
	class="pin-box {invalid ? 'refused' : ''} {disabled ? 'off' : ''}"
>
	{#snippet children({ cells })}
		{#each cells as cell, at (at)}
			<PinInput.Cell {cell} class="ui-pin-cell">
				{#if cell.char !== null && cell.char !== undefined}
					<span class="dot" aria-hidden="true"></span>
				{/if}
				{#if cell.hasFakeCaret}
					<span class="caret" aria-hidden="true"></span>
				{/if}
			</PinInput.Cell>
		{/each}
	{/snippet}
</PinInput.Root>

<style>
	:global(.pin-box) {
		display: inline-flex;
		gap: var(--space-2);
	}

	:global(.pin-box .ui-pin-cell) {
		position: relative;
		display: flex;
		align-items: center;
		justify-content: center;
		block-size: var(--control-height);
		aspect-ratio: 1;
		border: 1px solid var(--sift-line-strong);
		border-radius: var(--radius-md);
		background: var(--sift-surface-1);
		color: var(--sift-ink);
		font-variant-numeric: tabular-nums;
		transition: background var(--dur-instant) var(--ease);
	}

	:global(.pin-box .ui-pin-cell:hover) {
		background: var(--sift-surface-2);
	}

	:global(.pin-box.off .ui-pin-cell:hover) {
		background: var(--sift-surface-1);
	}

	:global(.pin-box .ui-pin-cell[data-active]) {
		box-shadow: var(--focus-ring);
	}

	:global(.pin-box.refused .ui-pin-cell) {
		border-color: var(--sift-bad-text);
	}

	:global(.pin-box.off .ui-pin-cell) {
		opacity: 0.5;
	}

	.caret {
		position: absolute;
		inset-block: var(--space-2);
		border-inline-start: 1px solid var(--sift-ink);
	}

	.dot {
		inline-size: var(--space-2);
		block-size: var(--space-2);
		border-radius: var(--radius-full);
		background: var(--sift-ink);
	}
</style>
