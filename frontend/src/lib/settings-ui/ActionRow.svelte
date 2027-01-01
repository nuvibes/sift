<script lang="ts">
	import type { Snippet } from 'svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Hint from '$lib/components/common/Hint.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import SplitButton from '$lib/components/common/SplitButton.svelte';
	import { actGlyph } from '$lib/design/button-glyphs';
	import type { IconName } from '$lib/design/icons';
	import PathCopy from './PathCopy.svelte';

	interface Props {
		label: string;
		help?: string;
		disclosure?: string | Snippet;
		action: string;
		actionLabel?: string;
		onclick: () => void;
		disabled?: boolean;
		why?: string;
		destructive?: boolean;
		busy?: boolean;
		icon?: IconName;
		note?: string;
		figure?: Snippet;
		trailingIcon?: IconName;
		trailingLabel?: string;
		ontrailing?: () => void;
		trailingMenu?: Snippet;
		actDisabled?: boolean;
		children?: Snippet;
		id?: string;
	}

	let {
		id,
		label,
		help,
		disclosure,
		action,
		actionLabel,
		onclick,
		disabled = false,
		why = '',
		destructive = false,
		busy = false,
		icon,
		note,
		figure,
		trailingIcon,
		trailingLabel,
		ontrailing,
		children,
		trailingMenu,
		actDisabled = false
	}: Props = $props();

	const glyph = $derived(actGlyph(action, icon));
</script>

<div class="row ruled-row" class:folded={Boolean(disclosure)} {id}>
	<div class="named path-host">
		<PathCopy name={label} />
		<span class="name">{label}</span>
		{#if help}<p class="help">{help}</p>{/if}
		{#if children}<div class="foot">{@render children()}</div>{/if}
	</div>
	<div class="control">
		{#if figure}<span class="note">{@render figure()}</span>{:else if note}<span class="note">
				{note}
			</span>{/if}
		<div class="press">
			{#if trailingIcon && trailingLabel}
				<SplitButton
					tone={destructive ? 'danger-quiet' : 'secondary'}
					icon={glyph}
					disabled={disabled || busy}
					leadDisabled={actDisabled}
					why={{ heading: action, sentence: why }}
					{busy}
					{onclick}
					{trailingIcon}
					{trailingLabel}
					{ontrailing}
					menu={trailingMenu}
				>
					{action}
				</SplitButton>
			{:else}
				<Hint onlyWhy heading={action} sentence={why}>
					<Button
						tone={destructive ? 'danger-quiet' : 'secondary'}
						icon={glyph}
						disabled={disabled || busy}
						{busy}
						aria-label={actionLabel}
						{onclick}
					>
						{action}
					</Button>
				</Hint>
			{/if}
		</div>
	</div>
	{#if typeof disclosure === 'string'}
		<div class="fold"><MoreAbout text={disclosure} row={() => label} /></div>
	{:else if disclosure}
		<div class="fold"><MoreAbout row={() => label}>{@render disclosure()}</MoreAbout></div>
	{/if}
</div>

<style>
	.row {
		display: grid;
		grid-template-columns: minmax(0, 1fr) minmax(var(--settings-control-col, 15rem), max-content);
		align-items: start;
		column-gap: var(--space-6);
		padding: var(--space-4) 0;
	}

	.row:not(:has(.help, .foot :global(*))) {
		align-items: center;
	}

	.foot:not(:has(:global(*))) {
		display: none;
	}

	.row.folded {
		grid-template-rows: auto 1fr;
		align-items: start;
	}

	.row.folded > .control {
		grid-area: 1 / 2 / span 2;
	}

	.fold {
		grid-column: 1;
		min-inline-size: 0;
	}

	:global(:is(.ruled-row, :has(> .ruled-row))) + .row,
	:global(:is(.ruled-row, :has(> .ruled-row)) + *) > .row:first-child {
		border-block-start: 1px solid var(--sift-line);
	}

	.named {
		overflow-wrap: anywhere;
		position: relative;
		min-width: 0;
	}

	.name {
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

	.control {
		--row-pack: flex-end;
		display: flex;
		flex-wrap: nowrap;
		justify-content: flex-end;
		align-items: center;
		gap: var(--space-3);
		min-block-size: var(--control-height);
	}

	.press {
		flex: 0 0 auto;
	}

	.note {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
		font-variant-numeric: tabular-nums;
		text-align: end;
		overflow-wrap: break-word;
		min-width: 0;
		flex: 0 1 auto;
	}

	@media (min-width: 768px) and (not ((pointer: coarse) and (max-height: 500px) and (max-width: 1023px))) {
		.note {
			max-inline-size: var(--settings-control-col);
		}
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.row {
			grid-template-columns: minmax(0, 1fr);
			row-gap: var(--space-3);
		}

		.row.folded {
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

		.row.folded > .control {
			grid-area: 2 / 1 / auto / -1;
		}

		.control {
			--row-pack: flex-start;
			justify-content: flex-start;
		}

		.note {
			text-align: start;
		}
	}
	.path-host {
		position: relative;
	}
</style>
