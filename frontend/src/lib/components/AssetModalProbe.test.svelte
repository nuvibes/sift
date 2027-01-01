<script lang="ts" module>
	export const handed: { props: Record<string, unknown> | null } = { props: null };
</script>

<script lang="ts">
	import Button from '$lib/components/common/Button.svelte';
	let props: Record<string, unknown> = $props();
	$effect.pre(() => {
		handed.props = props;
	});
</script>

<Button>First</Button>
<p class="probe-view">{props.id}</p>
<Button>Last</Button>
