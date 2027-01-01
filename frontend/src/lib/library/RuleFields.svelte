<script lang="ts">
	import Field from '$lib/components/common/Field.svelte';
	import MoreAbout from '$lib/components/common/MoreAbout.svelte';
	import Select from '$lib/components/common/Select.svelte';
	import Switch from '$lib/components/common/Switch.svelte';
	import IntoSight from './IntoSight.svelte';
	import { MOVE_COPY, type Timing } from './move-rules.svelte';

	interface Props {
		timing: Timing;
		checked: boolean;
		from?: string;
		to?: string;
	}

	let { timing = $bindable(), checked = $bindable(), from, to }: Props = $props();
</script>

<IntoSight question={from && to && from !== to ? { from, to } : null} />

<Field label={MOVE_COPY.when}>
	{#snippet control({ id, describedBy })}
		<Select
			{id}
			{describedBy}
			value={timing}
			options={MOVE_COPY.timings}
			onValueChange={(value) => (timing = value === 'pressed' ? 'pressed' : 'finished')}
		/>
	{/snippet}
</Field>
<Field label={MOVE_COPY.checked} help={MOVE_COPY.checkedHelp}>
	{#snippet control({ id, describedBy })}
		<Switch {id} {describedBy} bind:checked />
	{/snippet}
</Field>
<MoreAbout text={MOVE_COPY.checkedMore} />
