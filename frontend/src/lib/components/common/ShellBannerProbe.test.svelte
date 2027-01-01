<script lang="ts">
	import Button from './Button.svelte';
	import ShellBanner from './ShellBanner.svelte';

	interface Props {
		withAction?: boolean;
		testId?: string;
	}

	let { withAction = false, testId }: Props = $props();
</script>

{#snippet doIt()}
	<Button>Do it</Button>
{/snippet}

<ShellBanner {testId} action={withAction ? doIt : undefined}>Something worth knowing.</ShellBanner>
