<script lang="ts">
	/* A greyed press inside a Hint that speaks only when there is a reason, in a sheet that Escape
	   closes. */
	import Hint from './Hint.svelte';

	let { why = '' }: { why?: string } = $props();
	let name = $state('');
</script>

<Hint onlyWhy heading="Save" sentence={why || (name ? '' : 'Enter a name first.')}>
	<button type="button" disabled={name === ''}>Save</button>
</Hint>
<input bind:value={name} />
