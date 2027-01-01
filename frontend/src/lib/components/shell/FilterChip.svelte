<script lang="ts">
	/* WHY NOT BITS-UI: bits-ui has no chip, and neither does this: the shape is `Chip`, the control inside it is `Button`, the mark is `Checkbox`. */

	import Chip from '$lib/components/common/Chip.svelte';
	import Pressable from '$lib/components/common/Pressable.svelte';
	import Checkbox from '$lib/components/common/Checkbox.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import { valuesLabel } from '$lib/search/search.svelte';
	import { keptValueLabel } from '$lib/search/saved-searches.svelte';
	import { facetValueLabel } from './facet-labels';

	interface Props {
		field?: string | null;
		shown?: string | null;
		values: string[];
		all?: boolean;
		of?: number;
		matchShown?: boolean;
		excluded?: boolean;
		struck?: boolean;
		onselect?: () => void;
		href?: string;
		onremove?: () => void;
		onswitch?: () => void;
		problem?: string;
	}

	let {
		field = null,
		shown = null,
		values,
		all = false,
		of,
		matchShown = false,
		excluded = false,
		struck = excluded,
		onselect,
		href,
		onremove,
		onswitch,
		problem
	}: Props = $props();

	const word = $derived(shown ?? (field === 'in' ? 'folder' : field));

	const joined = $derived(
		valuesLabel(
			values.map((one) =>
				field === null ? one : (keptValueLabel(field, one) ?? facetValueLabel(field, one))
			),
			{ all }
		)
	);

	const combines = $derived((of ?? values.length) > 1 && !excluded);
	const switchable = $derived(Boolean(onswitch) && combines);
	const marked = $derived(matchShown && combines);
</script>

{#snippet matchGlyph()}
	{#if all}<span class="amp">&amp;</span>{:else}<Icon name="arrow_split" size={16} />{/if}
{/snippet}

{#snippet matchMark()}
	<span class="match" role="img" aria-label={all ? 'All of these' : 'Any of these'}>
		{@render matchGlyph()}
	</span>
{/snippet}

{#snippet anyOrAll()}
	<Tooltip label={all ? 'All of these' : 'Any of these'}>
		<Pressable
			class="in-chip"
			feedback="none"
			radius="sm"
			aria-label={all ? `All of these ${word ?? 'values'}` : `Any of these ${word ?? 'values'}`}
			onclick={() => onswitch?.()}
		>
			{@render matchGlyph()}
		</Pressable>
	</Tooltip>
{/snippet}

<Chip
	aside={switchable ? anyOrAll : marked ? matchMark : undefined}
	tone={problem ? 'state' : undefined}
	icon={problem ? 'error' : undefined}
	selected={!excluded}
	refused={excluded}
	{onselect}
	{href}
	{onremove}
	removeLabel="Remove the filter {word ?? 'query'}{field ? `: ${joined}` : ''}"
>
	{#snippet lead()}
		<span class="box"><Checkbox state={excluded ? 'out' : 'on'} mark /></span>
		{#if field}<span class="field">{word}:</span>{/if}
	{/snippet}
	{#if struck}<span class="unseen">not</span>{/if}
	<span class="value" class:struck>{joined}</span>
</Chip>

<style>
	.value.struck {
		color: var(--sift-bad-text);
		text-decoration: line-through;
		text-decoration-thickness: 1px;
	}

	:global(.pressable.in-chip.in-chip),
	.match {
		display: grid;
		place-items: center;
		inline-size: var(--icon-20);
		block-size: var(--chip-height);
		margin-inline: 0 calc(var(--chip-pad) * -1);
		color: var(--sift-ink-2);
		transition: color var(--dur-instant) var(--ease);
	}

	:global(.pressable.in-chip:hover:not(:disabled)) {
		color: var(--sift-ink);
	}

	.amp {
		font-size: var(--icon-14);
		font-weight: 600;
		line-height: 1;
	}

	.box {
		display: inline-flex;
		pointer-events: none;
	}

	.field {
		font: var(--text-data);
		opacity: 0.72;
	}
</style>
