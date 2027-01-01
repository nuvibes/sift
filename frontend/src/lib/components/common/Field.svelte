<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'Field',
		category: 'control',
		role: 'a label, its control, and the help or the error under it, laid out the one way',
		basis: 'own',
		states: ['default', 'with help', 'with an error', 'disabled']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: a label, its control and its help text, laid out. */
	import type { Snippet } from 'svelte';

	interface Props {
		label: string;
		help?: string;
		error?: string;
		hideLabel?: boolean;
		control: Snippet<[{ id: string; describedBy: string | undefined; invalid: boolean }]>;
	}

	let { label, help, error, hideLabel = false, control }: Props = $props();

	const uid = $props.id();
	const id = `field-${uid}`;
	const helpId = `${id}-help`;
	const errorId = `${id}-error`;

	const describedBy = $derived(
		[help ? helpId : null, error ? errorId : null].filter(Boolean).join(' ') || undefined
	);
</script>

<div class="field" class:bare={hideLabel}>
	<label class="label" class:unseen={hideLabel} for={id}>{label}</label>

	<div class="control">
		{@render control({ id, describedBy, invalid: Boolean(error) })}
	</div>

	{#if help}
		<p class="help" id={helpId}>{help}</p>
	{/if}

	{#if error}
		<p class="error" id={errorId} role="alert">{error}</p>
	{/if}
</div>

<style>
	.field {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
	}

	.field:has(.control :global(.switch)) {
		display: grid;
		grid-template-columns: 1fr auto;
		align-items: center;
		column-gap: var(--space-4);
		row-gap: var(--space-1);
	}

	.field:has(.control :global(.switch)) .label {
		grid-column: 1;
	}

	.field:has(.control :global(.switch)) .control {
		grid-column: 2;
		grid-row: 1;
		justify-self: end;
	}

	.field:has(.control :global(.switch)) .help,
	.field:has(.control :global(.switch)) .error {
		grid-column: 1 / -1;
	}

	.label {
		font: var(--text-label);
		color: var(--sift-ink-2);
	}

	.bare {
		gap: 0;
	}

	.help {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
	}

	.error {
		margin: 0;
		font: var(--text-body-sm);
		color: var(--sift-bad-text);
	}

	.control :global(input:not([type='checkbox'], [type='radio'])),
	.control :global(select),
	.control :global(textarea) {
		inline-size: 100%;
	}

	.control :global(.ui-select) {
		inline-size: fit-content;
	}
</style>
