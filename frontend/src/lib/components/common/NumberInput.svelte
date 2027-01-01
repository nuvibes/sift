<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'NumberInput',
		category: 'control',
		role: 'a number and its unit, with the unit picked from a short list',
		basis: 'site:<input type=number>; bits-ui:DropdownMenu',
		states: ['default', 'with a unit', 'disabled']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* DRESSED BY: .ui-menu (ContextMenu styles the surface every menu in the app is drawn on; the */
	/* WHY NOT BITS-UI: bits-ui has no number field. */
	import { untrack } from 'svelte';
	import { DropdownMenu } from 'bits-ui';
	import { phoneWidth } from './phone-width.svelte';
	import { sheetPresses } from './menu-touch';
	import SheetHead from './SheetHead.svelte';
	import { closesOnBack } from '$lib/shell/close-on-back.svelte';
	import ContextMenuItem from './ContextMenuItem.svelte';
	import Scroller from './Scroller.svelte';
	import Icon from '$lib/components/Icon.svelte';
	import { stage } from '$lib/components/shell/stage.svelte';
	import { CHOOSER_CHEVRON } from './Select.svelte';
	import { fromRung, openingRung, toRung, type Rung } from '$lib/shell/units';
	import PageShield from './PageShield.svelte';

	interface Props {
		value: number;
		id?: string;
		min?: number;
		max?: number;
		step?: number;
		disabled?: boolean;
		describedBy?: string;
		unit?: string;
		units?: Rung[];
		automatic?: string;
		width?: number;
		placeholder?: string;
		label?: string;
		autofocus?: boolean;
		onblur?: () => void;
		onchange: (value: number) => void;
	}

	let unitOpen = $state(false);

	const unitSheet = sheetPresses();
	$effect(() => {
		if (!unitOpen) unitSheet.reset();
	});

	function closeUnits(): void {
		unitOpen = false;
	}

	closesOnBack({ open: () => unitOpen, close: closeUnits });

	let {
		value,
		id,
		min,
		max,
		step = 1,
		disabled = false,
		describedBy,
		unit,
		units = [],
		automatic,
		width,
		placeholder,
		label,
		autofocus = false,
		onblur,
		onchange
	}: Props = $props();

	const opening = untrack(() => (units.length > 1 ? openingRung(units) : undefined));
	let rung = $state<Rung | undefined>(opening);

	const shownValue = $derived(rung ? toRung(value, rung) : value);

	const saved = $derived(String(shownValue));

	let typed = $state<string | null>(null);
	let editing = $state(false);

	const draft = $derived(typed ?? saved);

	const readingIsAutomatic = $derived(
		Boolean(automatic) && !editing && typed === null && value === 0
	);
	const shownText = $derived(readingIsAutomatic ? (automatic as string) : draft);

	const digits = $derived.by(() => {
		if (width !== undefined) return width;
		if (max === undefined) return Math.max(4, String(value).length);
		const readings = rung ? units.map((one) => toRung(max, one)) : [max];
		return Math.max(3, ...readings.map((one) => String(one).length + 1));
	});

	const sizes = $derived(
		[
			{ words: '0'.repeat(digits), figures: true },
			...[automatic, placeholder]
				.filter((one): one is string => Boolean(one))
				.map((words) => ({ words, figures: false }))
		].map((one, at) => ({ ...one, at }))
	);

	const hasTrailer = $derived(Boolean(rung) || Boolean(unit));

	const unitChars = $derived(
		rung ? Math.max(...units.map((one) => one.unit.length)) : (unit?.length ?? 0)
	);

	function clamp(next: number): number {
		let held = next;
		if (min !== undefined) held = Math.max(min, held);
		if (max !== undefined) held = Math.min(max, held);
		return held;
	}

	function commit(): void {
		editing = false;
		commitValue();
		onblur?.();
	}

	function commitValue(): void {
		const parsed = Number(draft.trim());
		if (draft.trim() === '' && automatic) {
			typed = null;
			if (value !== 0) onchange(0);
			return;
		}
		if (draft.trim() === '' || !Number.isFinite(parsed)) {
			typed = null;
			return;
		}
		const held = clamp(rung ? fromRung(parsed, rung) : Math.trunc(parsed));
		typed = null;
		if (held !== value) onchange(held);
	}

	function step_by(direction: 1 | -1): void {
		const from = Number(draft.trim());
		const base = Number.isFinite(from) ? from : shownValue;
		const stepped = base + direction * step;
		const held = clamp(rung ? fromRung(stepped, rung) : Math.trunc(stepped));
		typed = null;
		editing = false;
		if (held !== value) onchange(held);
	}

	function onkeydown(event: KeyboardEvent): void {
		if (event.key === 'ArrowUp') {
			event.preventDefault();
			step_by(1);
		} else if (event.key === 'ArrowDown') {
			event.preventDefault();
			step_by(-1);
		} else if (event.key === 'Enter') {
			event.preventDefault();
			commit();
		}
	}
</script>

<span
	class="number"
	class:trailered={hasTrailer}
	class:menu={Boolean(rung)}
	class:reads-automatic={readingIsAutomatic}
	style:--unit-chars={unitChars}
	style:--chevron="{CHOOSER_CHEVRON}px"
>
	<!-- svelte-ignore a11y_autofocus: off unless a caller says otherwise, and the one caller that
	does replaced the control being typed into with this box. -->
	<input
		{id}
		type="text"
		inputmode="numeric"
		autocomplete="off"
		spellcheck="false"
		class:automatic={readingIsAutomatic}
		value={shownText}
		{disabled}
		placeholder={automatic ?? placeholder}
		{autofocus}
		size={1}
		aria-label={label}
		aria-describedby={describedBy}
		role="spinbutton"
		aria-valuenow={value}
		aria-valuemin={min}
		aria-valuemax={max}
		oninput={(event) => {
			editing = true;
			typed = event.currentTarget.value;
		}}
		onfocus={(event) => {
			if (autofocus && !readingIsAutomatic) event.currentTarget.select();
			if (!readingIsAutomatic) return;
			editing = true;
			typed = '';
			event.currentTarget.value = '';
		}}
		onblur={commit}
		{onkeydown}
	/>
	{#each sizes as one (one.at)}
		<span class="sizer" class:figures={one.figures} aria-hidden="true" data-words={one.words}
		></span>
	{/each}
	{#if rung}
		<DropdownMenu.Root bind:open={unitOpen}>
			<DropdownMenu.Trigger
				class="unit-door"
				{disabled}
				aria-label={`${rung.unit}, unit for this number`}
			>
				<span class="unit-word" class:silent={readingIsAutomatic}>{rung.unit}</span>
				<Icon name="expand_more" size={CHOOSER_CHEVRON} />
			</DropdownMenu.Trigger>
			<DropdownMenu.Portal to={stage.whatFillsTheWindow ?? undefined}>
				<PageShield up={unitOpen} />
				{#if phoneWidth.yes}
					<!-- DRESSED BY: .menu-sheet (ContextMenu styles the sheet every menu is at a phone width) -->
					<DropdownMenu.ContentStatic
						class="ui-menu menu-sheet"
						aria-label="Unit for this number"
						onpointerdowncapture={unitSheet.down}
						onpointerupcapture={unitSheet.up}
						onclickcapture={unitSheet.click}
					>
						<SheetHead title="Unit" live={unitOpen} onclose={closeUnits} />
						{@render unitRows()}
					</DropdownMenu.ContentStatic>
				{:else}
					<DropdownMenu.Content class="ui-menu" aria-label="Unit for this number">
						{@render unitRows()}
					</DropdownMenu.Content>
				{/if}
			</DropdownMenu.Portal>
		</DropdownMenu.Root>
	{:else if unit}
		<span class="unit" class:silent={readingIsAutomatic}>{unit}</span>
	{/if}
</span>

{#snippet unitRows()}
	<Scroller arrows>
		{#each units as one (one.unit)}
			<ContextMenuItem
				label={one.unit}
				onselect={() => {
					typed = null;
					editing = false;
					rung = one;
				}}
			/>
		{/each}
	</Scroller>
{/snippet}

<style>
	.number {
		position: relative;
		display: inline-grid;
		grid-template-columns: auto;
		align-items: center;
		max-inline-size: 100%;
		--unit-cell: calc(var(--unit-chars) * 1ch + 2 * var(--space-2));
	}

	.number.menu {
		--unit-cell: calc(var(--unit-chars) * 1ch + var(--chevron) + var(--space-3));
	}

	.number input,
	.sizer {
		grid-area: 1 / 1;
		min-inline-size: 0;
	}

	.number input {
		inline-size: 100%;
	}

	.sizer {
		visibility: hidden;
		pointer-events: none;
		overflow: hidden;
		white-space: nowrap;
		block-size: 0;
		padding-inline: var(--space-3);
		border-inline: 1px solid transparent;
		font: var(--text-body);
	}

	.sizer::before {
		content: attr(data-words);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		.sizer {
			font-size: var(--field-text-phone);
		}
	}

	.sizer.figures {
		font-variant-numeric: tabular-nums;
	}

	.number.trailered input,
	.number.trailered .sizer {
		padding-inline-end: calc(var(--unit-cell) + var(--space-2));
	}

	input {
		font-variant-numeric: tabular-nums;
		text-align: end;
	}

	input:disabled {
		cursor: default;
	}

	input.automatic {
		font-variant-numeric: normal;
		text-align: start;
	}

	.number.reads-automatic :global(button.unit-door) {
		border-inline-start-color: transparent;
	}

	.silent {
		visibility: hidden;
	}

	.unit {
		position: absolute;
		inset-block: 1px;
		inset-inline-end: 1px;
		inline-size: var(--unit-cell);
		display: inline-flex;
		align-items: center;
		justify-content: center;
		color: var(--sift-ink-3);
		font: var(--text-body-sm);
		pointer-events: none;
	}

	:global(button.unit-door) {
		position: absolute;
		inset-block: 1px;
		inset-inline-end: 1px;
		inline-size: var(--unit-cell);
		display: inline-flex;
		align-items: center;
		justify-content: center;
		gap: var(--space-half);
		padding: 0;
		border: 0;
		border-inline-start: 1px solid var(--sift-line);
		border-radius: 0 var(--radius-md) var(--radius-md) 0;
		background: none;
		color: var(--foreground);
		font: var(--text-body-sm);
		cursor: pointer;
		transition:
			background var(--dur-instant) var(--ease),
			color var(--dur-instant) var(--ease);
	}

	@media (max-width: 767px), (pointer: coarse) and (max-height: 500px) and (max-width: 1023px) {
		:global(button.unit-door)::after {
			content: '';
			position: absolute;
			inset-block: -1px;
			inset-inline: 0 -1px;
		}
	}

	.unit-word {
		color: var(--sift-ink-3);
		transition: color var(--dur-instant) var(--ease);
	}

	:global(button.unit-door:hover:not(:disabled)) .unit-word,
	:global(button.unit-door[data-state='open']) .unit-word {
		color: inherit;
	}

	:global(button.unit-door:hover:not(:disabled)) {
		color: var(--hover-ink);
		background: color-mix(in srgb, currentColor var(--layer-hover), transparent);
	}

	:global(button.unit-door[data-state='open']) {
		color: var(--hover-ink);
		background: color-mix(in srgb, currentColor var(--layer-pressed), transparent);
	}

	:global(button.unit-door:disabled) {
		opacity: var(--disabled-opacity);
		cursor: default;
	}
</style>
