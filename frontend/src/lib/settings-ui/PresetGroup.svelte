<script lang="ts">
	import type { Snippet } from 'svelte';
	import LabelledRow from '$lib/components/common/LabelledRow.svelte';
	import Button from '$lib/components/common/Button.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import SettingGroup from './SettingGroup.svelte';
	import { drilldown } from './drilldown.svelte';
	import { momentary } from '$lib/tips/greyed';

	const MIXED = '__mixed__';

	const EDIT = 'Edit';

	interface Props {
		heading: string;
		help?: string;
		label: string;
		masterHelp?: string;
		options?: { value: string; label: string; note?: string }[];
		shared?: string | null;
		onchoose?: (value: string) => void;
		on?: boolean | null;
		onswitch?: (on: boolean) => void;
		fixed?: string;
		pageTitle: string;
		editLabel: string;
		keys?: readonly string[];
		children: Snippet;
		disabled?: boolean;
		actions?: Snippet;
	}

	let {
		heading,
		help,
		label,
		masterHelp,
		options,
		shared,
		onchoose,
		on = undefined,
		onswitch,
		fixed,
		pageTitle,
		editLabel,
		keys = [],
		children,
		disabled = false,
		actions
	}: Props = $props();

	const masters = $derived(
		[options !== undefined, on !== undefined, fixed !== undefined].filter(Boolean).length
	);
	$effect(() => {
		if (masters !== 1) {
			throw new Error(
				`the "${heading}" group needs exactly one of options, on or fixed, and it has ${masters}`
			);
		}
	});

	function openPage(): void {
		drilldown.open(pageTitle, children, EDIT);
	}

	$effect(() => drilldown.own(keys, openPage));

	const shownOptions = $derived(
		shared === null ? [...(options ?? []), { value: MIXED, label: 'Custom' }] : (options ?? [])
	);
</script>

<SettingGroup {heading} {help}>
	<LabelledRow {label} help={masterHelp}>
		{#if fixed !== undefined}
			<span class="fixed">{fixed}</span>
		{:else if on !== undefined}
			<Switch
				checked={on ?? false}
				{label}
				disabled={disabled || momentary(on === null)}
				onCheckedChange={(next) => onswitch?.(next)}
			/>
		{:else}
			<Select
				value={shared ?? MIXED}
				options={shownOptions}
				{label}
				{disabled}
				onValueChange={(next) => {
					if (next !== MIXED) onchoose?.(next);
				}}
			/>
		{/if}
	</LabelledRow>

	<LabelledRow label={editLabel} help="Choose a different answer for any one field.">
		<Button icon="edit" {disabled} onclick={openPage}>{EDIT}</Button>
	</LabelledRow>
	{@render actions?.()}
</SettingGroup>

<style>
	.fixed {
		align-self: center;
		font: var(--text-body);
		color: var(--sift-ink-3);
	}
</style>
