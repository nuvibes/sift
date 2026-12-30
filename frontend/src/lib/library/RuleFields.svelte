<script lang="ts">
	/* When a rule moves its files, and whether each copy is checked: what a rule asks beside its two
	   folders, wherever one is set. */
	import { Field, MoreAbout, Select, Switch } from '$lib/components/common';
	import { MOVE_COPY, type Timing } from './move-rules.svelte';

	let { timing = $bindable(), checked = $bindable() }: { timing: Timing; checked: boolean } =
		$props();
</script>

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
