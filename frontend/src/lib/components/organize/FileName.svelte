<script lang="ts" module>
	export function nameRuns(name: string): string[] {
		return name.split(/(?<=[._-])|(?<=[a-z])(?=[A-Z])/).filter((run) => run.length > 0);
	}
</script>

<script lang="ts">
	interface Props {
		name: string;
	}

	let { name }: Props = $props();

	const runs = $derived(nameRuns(name));
</script>

{#each runs as run, index (index)}{#if index > 0}<wbr />{/if}{run}{/each}
