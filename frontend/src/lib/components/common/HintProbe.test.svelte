<script lang="ts">
	import Hint from './Hint.svelte';

	let { disabled = false }: { disabled?: boolean } = $props();
</script>

<Hint heading="Turbo mode" sentence="Library tasks use the whole computer until you turn it off.">
	<button type="button" {disabled}>Turbo mode</button>
</Hint>
