<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'CeilingRow',
		category: 'composition',
		role: 'a number Sift chooses on Automatic and a person caps on Manual, with the number in use',
		basis: 'composes:SettingRow, Select',
		states: ['automatic', 'manual', 'its choice on another row']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	/* A ceiling: stored as 0 it is Automatic, its control greyed over the number Automatic uses;
	 * Manual starts from that number. */
	import { Select } from '$lib/components/common';
	import type { SettingEntry } from '$lib/settings-ui/settings';
	import { AUTOMATIC, CEILING } from './ceiling';
	import SettingRow from './SettingRow.svelte';

	interface Props {
		entry: SettingEntry;
		/** What is stored: 0 is Automatic. Held by the pane, like every row's. */
		value: unknown;
		onchange: (value: number) => void;
		/** Whether Automatic holds, where the row above has the choice; then none is drawn here. */
		automatic?: boolean;
		/** What greys the control, where the choice is on another row. */
		why?: string;
		showHelp?: boolean;
	}

	let { entry, value, onchange, automatic, why = CEILING.why, showHelp = true }: Props = $props();

	const stored = $derived(typeof value === 'number' ? value : AUTOMATIC);
	const onAutomatic = $derived(automatic ?? stored === AUTOMATIC);
	/* The control's own range: 0 is the choice beside it, never a number to land on. */
	const own = $derived<SettingEntry>({
		...entry,
		automatic_label: undefined,
		minimum: Math.max(1, entry.minimum ?? 1)
	});
	const uses = $derived(entry.automatic?.number ?? own.minimum ?? 1);
	const line = $derived(CEILING.line(entry, onAutomatic));
</script>

{#snippet choice()}
	<Select
		value={onAutomatic ? 'automatic' : 'manual'}
		options={CEILING.options}
		label={CEILING.choice(entry.label ?? entry.key)}
		onValueChange={(next) => onchange(next === 'automatic' ? AUTOMATIC : uses)}
	/>
{/snippet}

{#snippet said()}{line}{/snippet}

<SettingRow
	entry={own}
	value={onAutomatic ? uses : stored}
	locked={onAutomatic}
	why={onAutomatic ? why : undefined}
	beside={automatic === undefined ? choice : undefined}
	foot={line ? said : undefined}
	{showHelp}
	onchange={(next) => onchange(next as number)}
/>
