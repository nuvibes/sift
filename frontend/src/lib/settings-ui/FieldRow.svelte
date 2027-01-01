<script lang="ts">
	/* DRESSED BY: .name (LabelledRow styles the label its caller writes, as it does for SettingRow). */

	import type { Snippet } from 'svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';

	interface Props {
		label: string;
		help?: string;
		error?: string;
		id?: string;
		control: Snippet<[{ id: string; describedBy: string | undefined; invalid: boolean }]>;
		press?: Snippet;
		under?: Snippet;
		stacked?: boolean;
	}

	let { label, help, error, id, control, press, under, stacked = false }: Props = $props();

	const uid = $props.id();
	const boxId = `field-row-${uid}`;
	const helpId = `${boxId}-help`;
	const errorId = `${boxId}-error`;

	const describedBy = $derived(
		[help ? helpId : null, error ? errorId : null].filter(Boolean).join(' ') || undefined
	);
</script>

{#snippet named()}
	<label class="name" for={boxId}>{label}</label>
{/snippet}

<LabelledRow {id} name={named} {help} {helpId} wide besideField={press !== undefined} {stacked}>
	<div class="field-row" class:stacked>
		<div class="line">
			<div class="box">
				{@render control({ id: boxId, describedBy, invalid: Boolean(error) })}
			</div>
			{#if press}{@render press()}{/if}
		</div>
		{#if under}{@render under()}{/if}
		{#if error}<p class="error" id={errorId} role="alert">{error}</p>{/if}
	</div>
</LabelledRow>

<style>
	.field-row {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		inline-size: 100%;
		min-inline-size: 0;
	}

	.line {
		display: flex;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.stacked .line {
		align-items: flex-start;
	}

	.box {
		display: flex;
		justify-content: var(--row-pack, flex-end);
		flex: 1 1 0;
		min-inline-size: 0;
	}

	/* DRESSED BY: the box primitives. Only the width is this file's: a text box fills what the */
	.box > :global(:is(.text-input, .text-area, .password, .paste)) {
		inline-size: 100%;
	}

	.box :global(.password input) {
		inline-size: 100%;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.line {
			flex-wrap: wrap;
		}

		.box {
			min-inline-size: min-content;
		}
	}

	.error {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-bad-text);
	}
</style>
