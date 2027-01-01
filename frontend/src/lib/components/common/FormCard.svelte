<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'FormCard',
		category: 'composition',
		role: "a short form on a settings pane, its fields drawn as the pane's own rows",
		basis: 'own',
		states: ['default', 'with actions']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is nothing to behave. */

	import type { Snippet } from 'svelte';

	interface Props {
		title?: string;
		help?: string;
		onsubmit?: (event: SubmitEvent) => void;
		active?: boolean;
		children: Snippet;
		actions?: Snippet;
		[key: string]: unknown;
	}

	let { title, help, onsubmit, active = false, children, actions, ...rest }: Props = $props();

	function submitted(event: SubmitEvent) {
		event.preventDefault();
		onsubmit?.(event);
	}
</script>

{#snippet inside()}
	{#if title}<h3>{title}</h3>{/if}
	{#if help}<p class="help">{help}</p>{/if}
	{@render children()}
	{#if actions}<div class="actions">
			{@render actions()}
		</div>{/if}
{/snippet}

{#if onsubmit}
	<form {...rest} class="card ruled-row" class:active onsubmit={submitted}>{@render inside()}</form>
{:else}
	<div {...rest} class="card ruled-row" class:active>{@render inside()}</div>
{/if}

<style>
	.card {
		display: flex;
		flex-direction: column;
		gap: var(--space-2);
		margin: 0;
		padding-block: var(--space-2);
		border-radius: var(--radius-lg);
		transition:
			box-shadow var(--dur-instant) var(--ease),
			background var(--dur-instant) var(--ease);
	}

	:global(:is(.ruled-row, :has(> .ruled-row))) + .card:not(:has(> :global(.row:first-child))) {
		border-block-start: 1px solid var(--sift-line);
		border-start-start-radius: 0;
		border-start-end-radius: 0;
	}

	.card:has(> :global(.row)) {
		gap: 0;
		padding-block: 0;
	}

	.card:has(> :global(.row)) > h3 {
		padding-block-start: var(--space-4);
	}

	.card:has(> :global(.row)) > .help {
		margin-block-start: var(--space-1);
	}

	.card:has(> :global(.row)) > :is(h3, .help) + :not(:global(.row), .help) {
		margin-block-start: var(--space-3);
	}

	.card.active {
		box-shadow: inset 0 0 0 var(--hairline) var(--sift-accent);
		background: var(--sift-surface-2);
	}

	.card > :global(.field:not(:has(textarea))) {
		display: grid;
		grid-template-columns: minmax(0, 1fr) var(--settings-control-col-wide, min(26rem, 60%));
		column-gap: var(--space-6);
		row-gap: var(--space-1);
		align-items: start;
		padding-block: var(--space-4);
	}

	.card > :global(.field:not(:has(textarea)) > .label) {
		grid-column: 1;
		grid-row: 1;
		font: var(--text-body);
		font-weight: 600;
		color: var(--sift-ink);
		line-height: 1.3;
	}

	.card > :global(.field:not(:has(textarea)) > .help) {
		grid-column: 1;
		grid-row: 2;
		max-width: var(--reading-measure);
		line-height: 1.5;
	}

	.card > :global(.field:not(:has(textarea)) > .control) {
		grid-column: 2;
		grid-row: 1 / span 2;
		display: grid;
	}

	.card > :global(.field > .control > .pin-box) {
		justify-self: end;
	}

	.card > :global(.field:not(:has(textarea)) > .error) {
		grid-column: 2;
	}

	.card > :global(.field:has(textarea)) {
		padding-block: var(--space-4);
	}

	.card > :global(.field:has(textarea) > .label) {
		font: var(--text-body);
		font-weight: 600;
		color: var(--sift-ink);
	}

	.card > :global(.field ~ .field) {
		border-block-start: 1px solid var(--sift-line);
	}

	.card > :global(.strength) {
		align-self: flex-end;
		inline-size: var(--settings-control-col-wide);
		margin-block-start: calc(-1 * var(--space-3));
	}

	h3 {
		margin: 0;
		font: var(--text-h3);
		letter-spacing: var(--tracking-h2);
		color: var(--sift-ink);
		overflow-wrap: anywhere;
	}

	.actions {
		display: flex;
		justify-content: flex-end;
		gap: var(--space-2);
		padding-block-end: var(--space-2);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.card {
			--row-pack: flex-start;
		}

		.card > :global(.field:not(:has(textarea))) {
			grid-template-columns: minmax(0, 1fr);
		}

		.card > :global(.field:not(:has(textarea)) > .control),
		.card > :global(.field:not(:has(textarea)) > .error) {
			grid-column: 1;
			grid-row: auto;
		}

		.card > :global(.field > .control > .pin-box) {
			justify-self: start;
		}

		.card > :global(.strength) {
			inline-size: 100%;
		}
	}

	.help {
		margin: calc(-1 * var(--space-2)) 0 0;
		max-width: var(--reading-measure);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		line-height: 1.5;
	}
</style>
