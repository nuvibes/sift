<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'LabelledRow',
		category: 'composition',
		role: 'the two-column row a settings pane is made of: the label, then the control',
		basis: 'own',
		states: ['default', 'with help', 'wide control column', 'with a foot line', 'stacked']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* WHY NOT BITS-UI: there is nothing to behave. */

	import type { Snippet } from 'svelte';
	import MoreAbout from './MoreAbout.svelte';
	import PathCopy from '$lib/settings-ui/PathCopy.svelte';

	interface Props {
		label?: string;
		id?: string;
		name?: Snippet;
		help?: string;
		helpId?: string;
		disclosure?: string;
		children: Snippet;
		inert?: boolean;
		looseColumn?: boolean;
		wide?: boolean;
		foot?: Snippet;
		besideField?: boolean;
		stacked?: boolean;
	}

	let {
		label,
		id,
		name,
		help,
		helpId,
		disclosure,
		children,
		inert = false,
		looseColumn = false,
		wide = false,
		foot,
		besideField = false,
		stacked = false
	}: Props = $props();

	let named = $state<HTMLElement | null>(null);
	const isNamed = $derived(Boolean(label || name));
	const said = () => label ?? named?.querySelector('.name')?.textContent?.trim() ?? '';
</script>

<div
	{id}
	class="row ruled-row"
	class:name-alone={isNamed && !help && !disclosure && !(foot && !wide)}
	class:folded={Boolean(disclosure)}
	class:inert
	class:loose={looseColumn}
	class:wide
	class:beside-field={besideField}
	class:stacked
>
	<div class="named path-host" bind:this={named}>
		{#if isNamed}<PathCopy name={said} />{/if}
		{#if name}{@render name()}{:else if label}<span class="name">{label}</span>{/if}

		{#if help}<p class="help" id={helpId}>{help}</p>{/if}

		{#if foot && !wide}<div class="foot">{@render foot()}</div>{/if}
	</div>

	<div class="control">
		{@render children()}
	</div>

	{#if disclosure}<div class="fold"><MoreAbout text={disclosure} row={said} /></div>{/if}

	{#if foot && wide}<div class="foot spans">{@render foot()}</div>{/if}
</div>

<style>
	.row {
		display: grid;
		grid-template-columns: minmax(0, 1fr) var(--settings-control-col, 15rem);
		align-items: start;
		column-gap: var(--space-6);
		padding: var(--space-4) 0;
	}

	:global(:is(.ruled-row, :has(> .ruled-row))) + .row,
	:global(:is(.ruled-row, :has(> .ruled-row)) + *) > .row:first-child {
		border-block-start: 1px solid var(--sift-line);
	}

	:global(.choices) > .row,
	:global(.choices) > :global(*) > .row:first-child {
		border-block-start: 0;
	}

	.row.wide {
		grid-template-columns: minmax(0, 1fr) var(--settings-control-col-wide, min(26rem, 60%));
	}

	.row.stacked {
		grid-template-columns: minmax(0, 1fr);
		row-gap: var(--space-3);
	}

	.row.loose {
		grid-template-columns: minmax(0, 1fr) auto;
		align-items: baseline;
	}

	.row.folded:not(.stacked) {
		grid-template-rows: auto 1fr;
	}

	.row.folded:not(.stacked) > .control {
		grid-area: 1 / 2 / span 2;
	}

	.fold {
		grid-column: 1;
		min-inline-size: 0;
	}

	.row.name-alone:not(.stacked) {
		align-items: center;
	}

	.row.inert .named,
	.row.inert .fold,
	.row.inert .foot.spans {
		opacity: 0.5;
	}

	.named {
		position: relative;
		min-width: 0;
	}

	.named,
	.foot {
		overflow-wrap: anywhere;
	}

	.name,
	.named :global(.name) {
		display: block;
		font: var(--text-body);
		font-weight: 600;
		color: var(--sift-ink);
		line-height: 1.3;
	}

	.help {
		margin: var(--space-1) 0 0;
		max-width: var(--reading-measure);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		line-height: 1.5;
	}

	.foot {
		margin: var(--space-2) 0 0;
		max-width: var(--reading-measure);
		font: var(--text-body-sm);
		color: var(--sift-ink-3);
		line-height: 1.5;
	}

	.named > :is(.help, .foot):first-child {
		margin-block-start: 0;
	}

	.foot.spans {
		grid-column: 1 / -1;
	}

	.control {
		--row-pack: flex-end;
		display: flex;
		align-items: center;
		justify-content: flex-end;
		gap: var(--space-2);
		min-inline-size: 0;
	}

	.control :global(.number) {
		min-inline-size: var(--settings-number-min);
	}

	.row.beside-field .control > :global(.text-input) {
		flex: 1 1 0;
	}

	.row.loose .control {
		justify-content: flex-end;
		align-items: baseline;
		text-align: end;
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.row,
		.row.wide,
		.row.loose {
			grid-template-columns: minmax(0, 1fr);
			row-gap: var(--space-3);
		}

		.row.folded:not(.stacked) {
			grid-template-rows: none;
		}

		.row.folded {
			grid-template-columns: minmax(0, 1fr) auto;
		}

		.row.folded > .fold {
			grid-area: 1 / 2;
			margin-block: calc(-1 * var(--space-3));
			margin-inline-end: calc(-1 * var(--space-3));
		}

		.row.folded:not(.stacked) > .control,
		.row.folded.stacked > .control {
			grid-area: 2 / 1 / auto / -1;
		}

		.control,
		.row.loose .control {
			--row-pack: flex-start;
			justify-content: flex-start;
			text-align: start;
		}

		.row.loose:not(.folded, .stacked):has(> .named > .foot) {
			grid-template-columns: minmax(0, 1fr) fit-content(45%);
		}

		.row.loose:not(.folded, .stacked):has(> .named > .foot) > .control {
			--row-pack: flex-end;
			justify-content: flex-end;
			text-align: end;
		}
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.row:has(> .control :global(.switch)):not(:has(> .control :global(button:not(.switch)))) {
			position: relative;
			isolation: isolate;
			grid-template-columns: minmax(0, 1fr) auto;
			column-gap: var(--space-4);
		}

		.row.folded:has(> .control :global(.switch)):not(
				:has(> .control :global(button:not(.switch)))
			) {
			grid-template-columns: minmax(0, 1fr) auto auto;
			column-gap: var(--space-1);
		}

		.row.folded:not(:has(> .control :global(button:not(.switch))))
			> .control:has(:global(.switch)) {
			grid-area: 1 / 3;
		}

		.row.folded:has(> .control :global(.switch)):not(:has(> .control :global(button:not(.switch))))
			> .fold {
			align-self: center;
			margin-inline-end: 0;
		}

		.row:not(:has(> .control :global(button:not(.switch)))) > .control:has(:global(.switch)) {
			grid-area: 1 / 2;
			align-self: center;
		}

		.row:not(:has(> .control :global(button:not(.switch)))) > .control :global(.wrap),
		.row:not(:has(> .control :global(button:not(.switch)))) > .control :global(.switch) {
			position: static;
		}

		.row:not(:has(> .control :global(button:not(.switch)))) > .control :global(.switch)::before {
			inset: 0;
		}

		.row:has(> .control :global(.switch)) > .foot {
			grid-column: 1 / -1;
		}

		.row:has(> .control :global(.switch)) :is(.fold, .foot :global(:is(a, button, summary))) {
			position: relative;
			z-index: 1;
		}
	}

	.path-host {
		position: relative;
	}
</style>
