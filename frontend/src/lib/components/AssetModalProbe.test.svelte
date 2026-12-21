<script lang="ts" module>
	/* What the panel last handed the file view, so a test can call its callbacks. */
	export const handed: { props: Record<string, unknown> | null } = { props: null };
</script>

<script lang="ts">
	import { Button } from '$lib/components/common';
	/* Stands in for the file view inside the panel, keeping what it was handed. */
	let props: Record<string, unknown> = $props();
	$effect.pre(() => {
		handed.props = props;
	});
</script>

<Button>First</Button>
<p class="probe-view">{props.id}</p>
<Button>Last</Button>
