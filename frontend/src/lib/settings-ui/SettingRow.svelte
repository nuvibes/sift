<script lang="ts">
	/* DRESSED BY: .name (LabelledRow styles the label snippet its caller writes). The weight and the */

	import Hint from '$lib/components/common/Hint.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import NumberInput from '$lib/components/common/NumberInput.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Slider from '$lib/components/common/Slider.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import TextInput from '$lib/components/common/TextInput.svelte';
	import TimeField from '$lib/components/common/TimeField.svelte';
	import type { SelectOption } from '$lib/components/common/Select.svelte';
	import type { Snippet } from 'svelte';
	import { choiceFor, controlFor, optionsFor, PERCENT } from './control';
	import { ladderFor } from '$lib/shell/units';
	import type { SettingEntry } from '$lib/settings-ui/settings';

	interface Props {
		entry: SettingEntry;
		value: unknown;
		onchange: (value: unknown) => void;
		disabled?: boolean;
		locked?: boolean;
		beside?: Snippet;
		foot?: Snippet;
		why?: string;
		showHelp?: boolean;
		showDisclosure?: boolean;
		preview?: Snippet<[SelectOption]>;
		tooltip?: (value: string) => string | undefined;
	}

	let {
		entry,
		value,
		onchange,
		disabled: inert = false,
		locked = false,
		beside,
		foot,
		why,
		showHelp = true,
		showDisclosure = true,
		preview,
		tooltip
	}: Props = $props();

	const kind = $derived(controlFor(entry));
	const disabled = $derived(inert || locked);
	const options = $derived(
		optionsFor(entry).map((one) => ({ ...one, tooltip: tooltip?.(one.value) }))
	);
	const units = $derived(ladderFor(entry.unit));
	const helpId = $derived(`${entry.key}-help`);
	const rowId = $derived(`${entry.key}-control`);

	function commitNumber(next: number) {
		const low = entry.minimum ?? Number.NEGATIVE_INFINITY;
		const high = entry.maximum ?? Number.POSITIVE_INFINITY;
		onchange(Math.min(high, Math.max(low, Math.round(next))));
	}

	const shown = $derived(value ?? entry.default);

	let dragging = $state<number | null>(null);
	const reading = $derived(dragging ?? (typeof shown === 'number' ? shown : 0));

	$effect(() => {
		void value;
		dragging = null;
	});

	const help = $derived(showHelp ? entry.help : undefined);
	const disclosure = $derived(showDisclosure ? entry.disclosure : undefined);
</script>

{#snippet rowName()}
	<label class="name" for={rowId}>{entry.label ?? entry.key}</label>
{/snippet}

<LabelledRow id={entry.key} {help} {helpId} {disclosure} {inert} {foot} name={rowName}>
	{#if beside}
		<div class="pair">
			{@render beside()}
			{@render explained()}
		</div>
	{:else}
		{@render explained()}
	{/if}
</LabelledRow>

{#snippet explained()}
	{#if why}
		<Hint onlyWhy heading={entry.label ?? entry.key} sentence={why} stretch={kind === 'slider'}>
			{@render control()}
		</Hint>
	{:else}
		{@render control()}
	{/if}
{/snippet}

{#snippet control()}
	{#if kind === 'menu'}
		<div class="chooser">
			<Select
				id={rowId}
				value={String(value ?? entry.default ?? '')}
				{options}
				{disabled}
				{preview}
				describedBy={entry.help ? helpId : undefined}
				onValueChange={(next) => {
					const choice = choiceFor(entry, next);
					if (choice !== undefined) onchange(choice);
				}}
			/>
		</div>
	{:else if kind === 'toggle'}
		<Switch
			id={rowId}
			checked={value === true}
			{disabled}
			describedBy={entry.help ? helpId : undefined}
			onCheckedChange={(next) => onchange(next)}
		/>
	{:else if kind === 'slider'}
		<div class="slider">
			<Slider
				id={rowId}
				class="span"
				label={entry.label ?? entry.key}
				min={entry.minimum ?? 0}
				max={entry.maximum ?? 100}
				value={reading}
				valueText="{reading}{PERCENT}"
				{disabled}
				describedBy={entry.help ? helpId : undefined}
				oninput={(next) => (dragging = next)}
				onchange={(next) => commitNumber(next)}
			/>
			<span class="reading">{reading}{PERCENT}</span>
		</div>
	{:else if kind === 'number'}
		<NumberInput
			id={rowId}
			value={typeof value === 'number' ? value : ((entry.default as number) ?? 0)}
			min={entry.minimum}
			max={entry.maximum}
			unit={entry.unit ?? undefined}
			{units}
			automatic={entry.automatic_label}
			{disabled}
			describedBy={entry.help ? helpId : undefined}
			onchange={(next) => onchange(next)}
		/>
	{:else if kind === 'time'}
		<TimeField
			id={rowId}
			value={typeof value === 'string' ? value : ((entry.default as string) ?? '')}
			label={entry.label ?? entry.key}
			{disabled}
			describedBy={entry.help ? helpId : undefined}
			onchange={(next) => onchange(next)}
		/>
	{:else if kind === 'text'}
		<TextInput
			id={rowId}
			type="text"
			value={typeof value === 'string' ? value : (entry.default as string)}
			{disabled}
			describedBy={entry.help ? helpId : undefined}
			onchange={(event) => onchange(event.currentTarget.value)}
		/>
	{:else}
		<span class="unknown">Not shown, because this setting has no control yet</span>
	{/if}
{/snippet}

<style>
	.chooser {
		display: flex;
		justify-content: var(--row-pack, flex-end);
		min-inline-size: 0;
		max-inline-size: 100%;
	}

	.pair {
		display: flex;
		flex-wrap: wrap;
		align-items: center;
		justify-content: var(--row-pack, flex-end);
		gap: var(--space-2);
		min-inline-size: 0;
		max-inline-size: 100%;
	}

	.slider {
		display: flex;
		align-items: center;
		gap: var(--space-3);
		width: 100%;
	}

	/* DRESSED BY: .span (`Slider` draws the track, the fill and the thumb; this file only says that it */
	.slider :global(.span) {
		min-inline-size: 0;
	}

	.reading {
		min-width: 4ch;
		text-align: right;
		font-variant-numeric: tabular-nums;
		color: var(--sift-ink-2);
		font: var(--text-body-sm);
	}

	.unknown {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}
</style>
