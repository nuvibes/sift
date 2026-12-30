<script lang="ts">
	/* When a rule moves its files, and whether each copy is checked: what a rule asks beside its two
	   folders, wherever one is set. Over them, whom those folders would show files to. */
	import { Field, MoreAbout, Select, Switch } from '$lib/components/common';
	import IntoSight from './IntoSight.svelte';
	import { MOVE_COPY, type Timing } from './move-rules.svelte';

	interface Props {
		timing: Timing;
		checked: boolean;
		/** The folder the files leave, and the one they go to once it is chosen. */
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
