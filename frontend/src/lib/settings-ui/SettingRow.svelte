<script lang="ts">
	/* DRESSED BY: .name (LabelledRow styles the label snippet its caller writes). The weight and the
	   ink that separate a row's name from its help are the row component's, for every caller. */

	import Hint from '$lib/components/common/Hint.svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	/* One setting, one row: its name on the left, its control on the right, on the same line. */
	import {
		NumberInput,
		Select,
		Slider,
		Switch,
		TextInput,
		TimeField
	} from '$lib/components/common';
	import type { SelectOption } from '$lib/components/common';
	import type { Snippet } from 'svelte';
	import { choiceFor, controlFor, optionsFor, PERCENT } from './control';
	import { ladderFor } from '$lib/shell/units';
	import type { SettingEntry } from '$lib/settings-ui/settings';

	interface Props {
		entry: SettingEntry;
		/** The value to show. Held by the pane, so an optimistic write and its rollback are its own. */
		value: unknown;
		onchange: (value: unknown) => void;
		disabled?: boolean;
		/** Only the control greyed, its words left as they are: the value is real, and Sift's. */
		locked?: boolean;
		/** A choice drawn ahead of the control, that decides whose value it is. */
		beside?: Snippet;
		/** A line under the help about the value. */
		foot?: Snippet;
		/** Why it is greyed, one sentence. */
		why?: string;
		/** Off for a row inside a table that carries one sentence of help above all of them. */
		showHelp?: boolean;
		/** Off where "more about this" is not what the screen is for. */
		showDisclosure?: boolean;
		/** A picture beside each answer of a menu row, handed to the chooser's own `preview`. */
		preview?: Snippet<[SelectOption]>;
		/** The words each answer shows when highlighted, as the wall's own chooser does. */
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
	/* The units this number may be read in, if it is a number and if its unit has any. */
	const units = $derived(ladderFor(entry.unit));
	const helpId = $derived(`${entry.key}-help`);
	const rowId = $derived(`${entry.key}-control`);

	/* A whole number inside the setting's own range. */
	function commitNumber(next: number) {
		const low = entry.minimum ?? Number.NEGATIVE_INFINITY;
		const high = entry.maximum ?? Number.POSITIVE_INFINITY;
		onchange(Math.min(high, Math.max(low, Math.round(next))));
	}

	/** What the control shows: the stored value, or the declared default when nothing is stored. */
	const shown = $derived(value ?? entry.default);

	/* Where a slider is while it is being dragged. A range input fires `input` continuously
	 * (once per pixel of travel), and `change` once, on release. */
	let dragging = $state<number | null>(null);
	const reading = $derived(dragging ?? (typeof shown === 'number' ? shown : 0));

	$effect(() => {
		void value;
		dragging = null;
	});

	/* Off for a row inside a table that carries one sentence of help above all of them, so the
	   sentence is not repeated on every line of it. */
	const help = $derived(showHelp ? entry.help : undefined);
	const disclosure = $derived(showDisclosure ? entry.disclosure : undefined);
</script>

<!-- The row's shape is `LabelledRow`, shared with the facts on About and Users. -->
{#snippet rowName()}
	<label class="name" for={rowId}>{entry.label ?? entry.key}</label>
{/snippet}

<!-- The row's address is the setting's own key, so a link anywhere in the app can name the setting
     it is talking about rather than the section it is somewhere inside. -->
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
					/* Back to the declared choice, typed. See `choiceFor`. The menu hands over a
					   string, and a number setting's server refuses one. */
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
			<!-- The shared slider, which is where the filled part of the track comes from:
			     Chromium draws none by itself, so a setting would be a grey groove with a dot
			     on it and nothing to say how far along it was except the number beside it. -->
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
		<!-- As wide as this setting's own content (the digits of its maximum, its unit, the word
		     it shows for zero) and packed to the column's far edge like every control on the
		     pane: one right edge, never a box mostly empty. See `NumberInput`. -->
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
		<!--
			A clock, not a text box. See `control.ts` for how a setting comes to be one: the quiet
			hours hold `23:00` and a string is a string, so as free text they would accept `11pm`.
		-->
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
		<!-- Nothing here knows what this holds. Saying so beats drawing the nearest thing, which
			     would make a number a switch that could only fail. -->
		<span class="unknown">Not shown, because this setting has no control yet</span>
	{/if}
{/snippet}

<style>
	/* A row that hangs off a setting that is switched off. */
	/* A menu is as wide as its widest answer (`Select` measures it) and ends at the column's far
	   edge like every control on the pane: one right edge, never a box mostly empty. */
	/* Named for what it holds, not "menu": a class of that name is dressed app-wide as a POP-UP
	   menu (its own padding, corners, surface and shadow). */
	.chooser {
		display: flex;
		justify-content: var(--row-pack, flex-end);
		min-inline-size: 0;
		max-inline-size: 100%;
	}

	/* The choice, then the value it decides, ending where every control does. */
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

	/* DRESSED BY: .span (`Slider` draws the track, the fill and the thumb; this file only says that it
	   takes the width the row gives it). */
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

	/* Only the width. */
	.unknown {
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
	}
</style>
