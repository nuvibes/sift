<script lang="ts" module>
	import type { Column } from '$lib/components/common/DataRows.svelte';

	export const FACT_COLUMNS: readonly Column[] = [
		{ id: 'label', width: '9rem' },
		{ id: 'value', width: 'minmax(0, 1fr)' }
	];
</script>

<script lang="ts">
	import DataRows from '$lib/components/common/DataRows.svelte';
	import DataRow from '$lib/components/common/DataRow.svelte';
	import Tooltip from '$lib/components/common/Tooltip.svelte';
	import RecordValue from '$lib/components/record/RecordValue.svelte';
	import { fields, linkFor, type RecordSubject } from '$lib/entity/records.svelte';

	interface Props {
		subject: RecordSubject;
		values: Record<string, unknown>;
		label: string;
		given?: Readonly<Record<string, string>>;
	}

	let { subject, values, label, given = {} }: Props = $props();

	const BY_SHAPE: ReadonlySet<string> = new Set(['names', 'links']);

	function has(key: string): boolean {
		const held = values[key];
		if (held === null || held === undefined || held === '') return false;
		return !Array.isArray(held) || held.length > 0;
	}

	const shown = $derived(
		fields.onRecord(subject).filter((one) => !BY_SHAPE.has(one.kind) && has(one.key))
	);
</script>

{#if shown.length > 0}
	<DataRows items={shown} key={(one) => one.key} {label} columns={FACT_COLUMNS} edges>
		{#snippet row(one)}
			<DataRow compact cells={{ label: named, value: said }} />
			{#snippet named()}<span class="label">{one.label}</span>{/snippet}
			{#snippet said()}
				{#if given[one.key]}
					<Tooltip label={given[one.key]} placement="top" shrinks>
						<RecordValue kind={one.kind} value={values[one.key]} link={linkFor(one, values)} />
					</Tooltip>
				{:else}
					<RecordValue kind={one.kind} value={values[one.key]} link={linkFor(one, values)} />
				{/if}
			{/snippet}
		{/snippet}
	</DataRows>
{/if}

<style>
	.label {
		font: var(--text-label);
		color: var(--sift-ink-3);
	}
</style>
