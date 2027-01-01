<script lang="ts" module>
	import type { DesignEntry } from '$lib/design/entry';

	export const design = {
		name: 'DateField',
		category: 'control',
		role: 'a date typed one segment at a time, with a calendar behind it',
		basis: 'bits-ui:DateField',
		states: ['empty', 'filled', 'disabled']
	} satisfies DesignEntry;
</script>

<script lang="ts">
	import { DateField } from 'bits-ui';
	import { CalendarDate, type DateValue } from '@internationalized/date';

	interface Props {
		value?: string;
		onchange?: (value: string) => void;
		id?: string;
		label?: string;
		describedBy?: string;
		disabled?: boolean;
	}

	let { value = '', onchange, id, label, describedBy, disabled = false }: Props = $props();

	function toValue(day: string | undefined): DateValue | undefined {
		const parts = day?.match(/^(\d{4})-(\d{2})-(\d{2})$/);
		if (!parts) return undefined;
		return new CalendarDate(Number(parts[1]), Number(parts[2]), Number(parts[3]));
	}

	function toText(day: DateValue | undefined | null): string {
		if (!day) return '';
		return `${String(day.year).padStart(4, '0')}-${String(day.month).padStart(2, '0')}-${String(day.day).padStart(2, '0')}`;
	}

	const picked = $derived(toValue(value));
</script>

<DateField.Root value={picked} {disabled} onValueChange={(next) => onchange?.(toText(next))}>
	<div class="date-field" role="group" aria-label={label}>
		<DateField.Input>
			{#snippet children({ segments })}
				{#each segments as { part, value: text }, at (at)}
					<DateField.Segment
						{part}
						class="segment"
						id={part === 'day' ? id : undefined}
						aria-describedby={part === 'day' ? describedBy : undefined}
					>
						{text}
					</DateField.Segment>
				{/each}
			{/snippet}
		</DateField.Input>
	</div>
</DateField.Root>
